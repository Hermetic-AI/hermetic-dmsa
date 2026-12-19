"""核验八组配对结果，导出可筛选的离线报告。"""

import csv
import json
from collections import Counter
from html import escape
from pathlib import Path

from benchmarks.comparison import business_view, incremental
from benchmarks.p7 import build, run
from benchmarks.p7.build import ROOT
from benchmarks.p7.run import NEW, score
from benchmarks.p61.data import GROUPS, check, checksum
from benchmarks.p61.report import END, HEAD, table
from benchmarks.p61.results import load_rows, paired
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

ALL = GROUPS + NEW


def read(path: Path) -> Json:
    """拒绝缺失的断点。"""
    if not path.exists():
        raise ConsoleError("缺失 " + path.name)
    data: Json = json.loads(path.read_text("utf8"))
    return data


def verify(prompt: str, schema: Json) -> Json:
    """复核期间不调用模型。"""
    import hashlib

    key = hashlib.sha256(json.dumps([prompt, schema], sort_keys=True).encode()).hexdigest()
    record = read(ROOT / "cache" / (key + ".json"))
    if "failure" in record:
        raise ConsoleError(record["failure"])
    value: Json = record["result"]
    return value


def rows() -> list[Json]:
    """逐项回放状态及评分，检查答案是否来自相同的交付。"""
    for name, mods in [("build", [incremental, build]), ("run", [business_view, run])]:
        meta = read(ROOT / (name + ".json"))
        if meta["base"] != check() or meta["files"] != {
            Path(m.__file__ or "").name: checksum(Path(m.__file__ or "")) for m in mods
        }:
            raise ConsoleError("协议变化")
    data = load_rows()
    for r in data:
        events = read(ROOT / "stories" / (r["story"] + ".json"))["events"]
        row = read(ROOT / "cases" / (r["id"] + ".json"))
        if (
            row["id"] != r["id"]
            or not row["done"]
            or events != incremental.ingest(r["texts"], verify)
        ):
            raise ConsoleError("批次未通过检查")
        plan = business_view.bind(r["query"], r["texts"], events, verify)
        if plan != row["plan"] or r["answers"].keys() & row["answers"].keys():
            raise ConsoleError("计划或缓存冲突")
        answers = {**r["answers"], **row["answers"]}
        r.update(events=events, plan=plan, generated=len(row["answers"]))
        for g in NEW:
            rec = business_view.view(r["texts"], events, plan, g == NEW[-1])
            pred = answers[",".join(map(str, rec["keep"]))]
            rec.update(score(rec["keep"], pred, r))
            if rec != row[g]:
                raise ConsoleError("计分不一致")
            r[g] = rec
    return data


def count(data: list[Json]) -> Json:
    """同题、同历史分别统计。"""
    out: Json = {}
    for g in ALL:
        counts = {k: sum(r[g][k] for r in data) for k in ("correct", "exact", "lost", "noise")}
        totals = Counter(r["story"] for r in data if r[g]["correct"])
        out[g] = {
            **counts,
            "complete": sum(v == 3 for v in totals.values()),
            "avg": sum(len(r[g]["keep"]) for r in data) / len(data),
        }
    return out


def detail(r: Json) -> str:
    """原文、提取、筛选和答案同时展示。"""
    tags = [r["kind"], "d" + str(r["depth"])]
    last = r["P7.2"]
    if last["lost"]:
        tags.append("lost")
    if last["keep"] != r["P7.1"]["keep"]:
        tags.append("changed")
    if last["correct"] != r["P3.3"]["correct"]:
        tags.append("win" if last["correct"] else "loss")
    body = f'<details class="{" ".join(tags)}"><summary>{r["id"]} · {r["kind"]} · '
    body += f"{escape(r['query'])}</summary>"
    body += "<ol>" + "".join("<li>" + escape(t) + "</li>" for t in r["texts"].values()) + "</ol>"
    body += f"<b>标注 {escape(r['gold'])}　来源 {r['keep']}</b>"
    body += table(
        ["版本", "短答", "预测", "来源", "漏证据"],
        [
            [
                g,
                "✓" if r[g]["correct"] else "×",
                r[g]["prediction"],
                str(r[g]["keep"]),
                "是" if r[g]["lost"] else "否",
            ]
            for g in ALL
        ],
    )
    body += (
        "<pre style='white-space:pre-wrap'>"
        + escape(json.dumps([r["plan"], last["trace"], r["events"]], ensure_ascii=False, indent=1))
        + "</pre>"
    )
    return body + "</details>"


def main() -> None:
    """生成报告、逐题长表与聚类配对差值。"""
    data = rows()
    kinds = list(dict.fromkeys(r["kind"] for r in data))
    groups = {
        "全部": data,
        **{k: [r for r in data if r["kind"] == k] for k in kinds},
        **{f"{d}层": [r for r in data if r["depth"] == d] for d in (3, 4, 5)},
    }
    stats = {k: count(v) for k, v in groups.items()}
    pairs = {
        a + "→" + b: {m: paired(data, a, b, m) for m in ("correct", "exact", "lost")}
        for b in NEW
        for a in ALL[: ALL.index(b)]
    }
    changed = [r["id"] for r in data if r["P7.1"]["keep"] != r["P7.2"]["keep"]]
    result = {
        "official_score": None,
        "counts": stats,
        "pairs": pairs,
        "changed": changed,
        "new_answers": sum(r["generated"] for r in data),
        "modes": dict(Counter(r["plan"]["mode"] for r in data)),
        "invalid_sources": sum(
            len({e["id"] for e in r["events"] if not e["valid"]}) for r in data[::3]
        ),
    }
    (ROOT / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf8")
    with (ROOT / "scores.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "题号",
                "场景",
                "领域",
                "问题",
                "答案",
                "来源",
                "版本",
                "预测",
                "交付",
                "短答正确",
                "证据全对",
                "漏证据",
            ]
        )
        for r in data:
            for g in ALL:
                p = r[g]
                fields = [
                    r["id"],
                    r["kind"],
                    r["domain"],
                    r["query"],
                    r["gold"],
                    r["keep"],
                    g,
                    p["prediction"],
                    p["keep"],
                    p["correct"],
                    p["exact"],
                    p["lost"],
                ]
                writer.writerow(
                    [
                        "'" + x
                        if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@"))
                        else x
                        for x in fields
                    ]
                )
    html = HEAD.replace("六组", "八组")
    html += "<aside>前六组重放冻结推理。P7.1 分批提取并按问题选证，P7.2 增加对象和成员回放。"
    html += "相同题目和原件顺序共享短答。已知旧版错例，本轮属于回归评测。</aside>"
    html += table(
        ["版本", "答对 / 120", "证据全对", "漏证据", "三问全对 / 40", "平均交付"],
        [
            [g, *[str(c[k]) for k in ("correct", "exact", "lost", "complete")], f"{c['avg']:.2f}"]
            for g, c in stats["全部"].items()
        ],
    )
    html += "<h2>各场景短答命中数</h2>" + table(
        ["场景", "题量", *ALL],
        [[k, str(len(groups[k])), *[str(v[g]["correct"]) for g in ALL]] for k, v in stats.items()],
    )
    html += "<h2>短答变化 · 按历史重采样 95% 区间</h2>" + table(
        ["比较", "赢", "输", "平", "差值（百分点）", "区间"],
        [
            [
                k,
                str(v["wins"]),
                str(v["losses"]),
                str(v["ties"]),
                f"{v['pp']:+.2f}",
                " 至 ".join(f"{n:.2f}" for n in v["interval"]),
            ]
            for k, p in pairs.items()
            if (v := p["correct"])
        ],
    )
    html += f"<h2>逐题核对</h2><p>P7.2 改变 {len(changed)} 题的交付。展开查看原文和判断记录。</p>"
    for options in [
        {k: k for k in kinds},
        {
            "lost": "P7.2 漏证据",
            "changed": "对象回放改变交付",
            "win": "比 P3.3 答对更多",
            "loss": "比 P3.3 退步",
        },
    ]:
        html += (
            '<select aria-label="筛选"><option value="">全部</option>'
            + "".join(f'<option value="{k}">{v}</option>' for k, v in options.items())
            + "</select>"
        )
    html += '<input placeholder="搜索题号或原文"><span id="count"></span>'
    (ROOT / "compare.html").write_text(html + "".join(detail(r) for r in data) + END, "utf8")


if __name__ == "__main__":
    main()
