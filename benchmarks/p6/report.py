"""从逐题日志生成可离线筛选的配对报告。"""

from __future__ import annotations

import json
from html import escape
from statistics import mean

from benchmarks.p6.run import OUT, SHA, cases
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

LABEL = {
    "replace": "替换",
    "override": "条件覆盖",
    "rollback": "回退",
    "add": "追加",
    "proposal": "提案",
    "deny": "否认",
    "independent": "不同对象或属性",
    "unknown": "未决",
}
HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>P6 专项评测 · P2 与 P3</title><style>
body{background:#f4f7f9;color:#182c3c;font:16px/1.65 system-ui;margin:36px auto;
max-width:1100px;padding:0 4%}h1,h2{line-height:1.3}small{color:#48667d}
section{overflow:auto;background:white;border-radius:12px;margin:16px 0}
table{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap}
th,td{padding:10px 16px;border-bottom:1px solid #e0e6ec}th{background:#193750;color:white}
td:first-child,th:first-child{text-align:left}
summary,select{cursor:pointer}select{padding:7px 12px;font:inherit;color:inherit;border-radius:8px}
details{background:white;padding:12px 16px;margin:8px 0;border-radius:8px}
b{color:#096651}em{color:#a33e25;font-style:normal}aside{padding:16px;background:#e0f0ef}
@media(max-width:620px){body{font-size:14px}h1{font-size:23px}}
</style><body><small>HERMETIC DMSA　/　P6 v1　·　official_score: null · 本地代理指标</small>
<h1>语义条件与修订意图 · 配对评测</h1>
<p>60 道手写开发题 · 11 个领域 · 7 类意图 · Qwen3 8B · 固定候选原件</p>"""
TAIL = """<script>
const filters=document.querySelectorAll('select');
function update(){let n=0;for(const d of document.querySelectorAll('details')){
 d.hidden=Array.from(filters).some(s=>s.value&&!d.classList.contains(s.value));
 if(!d.hidden)n++}document.getElementById('count').textContent=n+' 题'}
filters.forEach(s=>s.onchange=update);update()</script></body></html>"""


def rate(rows: list[Json], group: str, key: str) -> str:
    """展示分子、分母和占比。"""
    n = sum(r[group][key] for r in rows)
    return f"{n}/{len(rows)} · {n / len(rows):.1%}"


def pair(rows: list[Json], key: str) -> tuple[int, int]:
    """按题统计新增和丢失。"""
    return (
        sum(r["P3"][key] and not r["P2"][key] for r in rows),
        sum(r["P2"][key] and not r["P3"][key] for r in rows),
    )


def table(rows: list[Json], name: str) -> str:
    """按领域或总体显示证据与短答。"""
    values = [rate(rows, g, k) for k in ("exact", "correct") for g in ("全部保留", "P2", "P3")]
    return "<tr><td>" + escape(name) + "</td>" + "".join(f"<td>{v}</td>" for v in values) + "</tr>"


def reversed_last(audit: Json) -> bool:
    """最后一条不可能被更晚的已交付原件替换。"""
    return bool(audit.get("items") and audit["items"][-1]["state"] == "superseded")


def detail(c: Json, r: Json) -> str:
    """原件按时间排列，标签与模型输出均转义。"""
    a, b = r["P2"], r["P3"]
    tags = [c["domain"], c["intent"]]
    for key in ("exact", "correct"):
        if a[key] != b[key]:
            tags.append(key + ("up" if b[key] else "down"))
    if b["lost"]:
        tags.append("lost")
    audit = r["audit"]
    if reversed_last(audit):
        tags.append("direction")
    if audit["status"] != "ok":
        tags.append("fallback")
    pred = LABEL.get(audit.get("intent", ""), "回退保留")
    html = f"""<details class="{" ".join(tags)}"><summary>
    <small>{c["id"]} · {c["domain"]}</small>　{escape(c["query"])}　"""
    for label in ("P2", "P3"):
        html += label + (" <b>答对</b> " if r[label]["correct"] else " <em>未命中</em> ")
    html += "</summary><ol>"
    for i, t in c["texts"].items():
        state = audit["items"][i - 1]["state"] if audit.get("items") else "—"
        html += f"<li>{escape(t)}　<small>P3 判断 {escape(state)}</small></li>"
    html += f"""</ol><p>末条意图　标注 {LABEL[c["intent"]]} · P3 {pred}
    条件摘录　{escape(audit.get("condition", "") or "—")}</p>
    <p>参考证据 {c["keep"]}　短答 {escape(c["gold"])}</p>"""
    for g in ("全部保留", "P2", "P3"):
        html += f"<p>{g} 保留 {r[g]['keep']}　回答 {escape(r[g]['prediction'])}</p>"
    return html + "</details>"


def build() -> None:
    """拒绝混跑或缺题。"""
    data = cases()
    rows = [json.loads(line) for line in (OUT / "paired.jsonl").read_text("utf8").splitlines()]
    if (
        [r["id"] for r in rows] != [c["id"] for c in data]
        or {r["sha"] for r in rows} != {SHA}
        or len({(r["protocol"], r["model"]) for r in rows}) != 1
    ):
        raise ConsoleError("配对记录不完整")
    controls = [json.loads(line) for line in (OUT / "control.jsonl").read_text("utf8").splitlines()]
    for row, ref in zip(rows, controls, strict=True):
        if any(row[k] != ref[k] for k in ("id", "sha", "model", "protocol")):
            raise ConsoleError("对照组不匹配")
        row["全部保留"] = ref["all"]
    domains = list(dict.fromkeys(c["domain"] for c in data))
    good = sum(c["intent"] == r["audit"].get("intent") for c, r in zip(data, rows, strict=True))
    invalid = sum(r["audit"]["status"] != "ok" for r in rows)
    backwards = sum(reversed_last(r["audit"]) for r in rows)
    ea, eb = pair(rows, "exact")
    ca, cb = pair(rows, "correct")
    html = (
        HEAD
        + f"""<aside>相对 P2，P3 的证据集合新增命中 {ea} 题、丢失 {eb} 题。
    短答新增命中 {ca} 题、丢失 {cb} 题。末条意图匹配 {good}/60，
    其中校验未通过或异常的 {invalid} 题按未命中计。
    {backwards} 题将末条标为已被后文替换，程序保留了该条。
    语义步骤平均 {mean(r["seconds"] for r in rows):.2f} 秒。</aside>
    <section><table><tr><th>领域</th><th>全留证据全对</th>
    <th>P2 证据全对</th><th>P3 证据全对</th>
    <th>全留短答</th><th>P2 短答</th><th>P3 短答</th></tr>"""
    )
    html += table(rows, "全部")
    for d in domains:
        html += table([r for r in rows if r["domain"] == d], d)
    html += "</table></section>"
    for g in ("全部保留", "P2", "P3"):
        html += f"<p>{g}　漏掉必要证据 {rate(rows, g, 'lost')}"
        html += f"　保留多余原件 {rate(rows, g, 'noise')}</p>"
    html += """<aside>复核第 42 题，P2 的“8元”和 P3 的“8”数值相同，严格短答仅接受后者。
    第 51 题中，模型摘出了时间区间，却在截止日后保留临时值、隐藏常规值。
    可用下方筛选器检查原件与方向冲突。</aside>"""
    html += """<p>证据全对要求来源集合恰好等于标注。短答忽略大小写、空白和列表顺序，近义词可能判错。
    全留组是追加的诊断对照。
    P2 使用预填的粗粒度字段，P3 直接读同一批原文。相同证据复用回答。测试不包含全库检索、
    图像识别或录音识别。历史题保留变更轨迹。题目与标注未经过独立复核。</p><h2>逐题复核</h2>"""
    for name, choices in [
        ("全部领域", {d: d for d in domains}),
        ("全部意图", LABEL),
        (
            "全部结果",
            {
                "exactup": "证据改善",
                "exactdown": "证据退步",
                "correctup": "回答改善",
                "correctdown": "回答退步",
                "lost": "P3 漏证据",
                "fallback": "P3 回退",
                "direction": "末条方向冲突",
            },
        ),
    ]:
        html += f'<select aria-label="{name}"><option value="">{name}</option>'
        html += (
            "".join(f'<option value="{k}">{v}</option>' for k, v in choices.items()) + "</select> "
        )
    html += '<span id="count"></span>'
    html += "".join(detail(c, r) for c, r in zip(data, rows, strict=True))
    (OUT / "compare.html").write_text(html + TAIL, encoding="utf8")


if __name__ == "__main__":
    build()
