"""独立核验来源、计分和共享答案；按历史聚类计算成对差值区间。"""

from __future__ import annotations

import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from benchmarks.p6.run import normalize
from benchmarks.p61.data import GROUPS, OUT, cases, check
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def validate(case: Json, row: Json, meta: Json) -> None:
    """仅接受已完成且每列可由日志复算的配对。"""
    if not row.get("done") or row["meta"] != meta or row["id"] != case["id"]:
        raise ConsoleError("结果未完成或签名不符")
    for g in GROUPS:
        rec = row[g]
        kept = rec["keep"]
        if kept != sorted(set(kept)) or not set(kept) <= case["texts"].keys():
            raise ConsoleError("交付顺序或来源越界")
        pred = row["answers"][",".join(map(str, kept))]
        expected = set(case["keep"])
        checks = {
            "correct": normalize(pred) == normalize(case["gold"]),
            "exact": set(kept) == expected,
            "noise": bool(set(kept) - expected),
            "lost": bool(expected - set(kept)),
            "prediction": pred,
        }
        if any(rec[key] != val for key, val in checks.items()):
            raise ConsoleError("计分校验失败")


def load_rows() -> list[Json]:
    """只读采集，报告不回写原件与评测检查点。"""
    meta = check()
    rows = []
    for c in cases():
        path = OUT / "cases" / (c["id"] + ".json")
        if not path.exists():
            raise ConsoleError("未跑完")
        row = json.loads(path.read_text("utf8"))
        validate(c, row, meta)
        rows.append({**c, **row})
    return rows


def paired(rows: list[Json], a: str, b: str, metric: str) -> Json:
    """同一历史的三个问题始终一起抽样。"""
    deltas: dict[str, list[int]] = defaultdict(list)
    diff: Counter[int] = Counter()
    for r in rows:
        delta = int(r[b][metric]) - int(r[a][metric])
        deltas[r["story"]].append(delta)
        diff[delta] += 1
    sums = [sum(group) for group in deltas.values()]
    rng = random.Random(61)
    draws = sorted(100 * sum(rng.choices(sums, k=len(sums))) / len(rows) for _ in range(10000))
    return {
        "wins": diff[1],
        "losses": diff[-1],
        "ties": diff[0],
        "pp": 100 * sum(sums) / len(rows),
        "interval": [draws[250], draws[9749]],
    }


def counts(rows: list[Json]) -> Json:
    """同时给出问题级计数及同一历史三问全对的数量。"""
    record: Json = {}
    for g in GROUPS:
        record[g] = {k: sum(r[g][k] for r in rows) for k in ("correct", "exact", "lost", "noise")}
        stories = Counter(r["story"] for r in rows if r[g]["correct"])
        record[g]["complete"] = sum(n == 3 for n in stories.values())
        record[g]["evidence_recall"] = mean(
            len(set(x["keep"]) & set(x[g]["keep"])) / len(x["keep"]) for x in rows
        )
        record[g]["retained"] = mean(len(x[g]["keep"]) for x in rows)
        record[g]["precision"] = mean(
            len(set(x["keep"]) & set(x[g]["keep"])) / max(1, len(x[g]["keep"])) for x in rows
        )
    return {"n": len(rows), "groups": record}


def summary(rows: list[Json]) -> Json:
    """标出原生上限，不把共享答案数误报为模型调用次数。"""
    slices = {
        name: counts([r for r in rows if r["kind"] == name])
        for name in dict.fromkeys(r["kind"] for r in rows)
    }
    sizes = [("2–6", 2, 6), ("7–12", 7, 12), ("13+", 13, 1000)]
    sizes_out = {
        name: counts([r for r in rows if lo <= len(r["texts"]) <= hi]) for name, lo, hi in sizes
    }
    comparisons = {
        f"{g}→P3.5": {k: paired(rows, g, "P3.5", k) for k in ("correct", "exact")}
        for g in GROUPS[:-1]
    }
    return {
        "official_score": None,
        "overall": counts(rows),
        "kinds": slices,
        "length": sizes_out,
        "depth": {str(d): counts([r for r in rows if r["depth"] == d]) for d in (3, 4, 5)},
        "paired": comparisons,
        "answers": sum(len(r["answers"]) for r in rows),
        "diff34": sum(r["P3.4"]["keep"] != r["P3.3"]["keep"] for r in rows),
        "diff35": sum(r["P3.5"]["keep"] != r["P3.4"]["keep"] for r in rows),
        "semantic": dict(Counter(r["audit"]["status"] for r in rows)),
        "events": dict(Counter(r["bundle"]["status"] for r in rows)),
        "seconds": {k: mean(r[k] for r in rows) for k in ("semantic_s", "extract_s")},
    }


def export(rows: list[Json], folder: Path) -> None:
    """每题一行的题库，以及每题每组一行的复核表。"""
    with (folder / "dataset.jsonl").open("w", encoding="utf8") as f:
        for x in cases():
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with (folder / "scores.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "题号",
                "主题",
                "类型",
                "嵌套层数",
                "原件数",
                "问题",
                "版本",
                "标准答案",
                "预测",
                "目标来源",
                "交付来源",
                "短答正确",
                "证据全对",
                "漏证据",
                "多余证据",
                "语义状态",
                "字段状态",
            ]
        )
        for r in rows:
            for g in GROUPS:
                p = r[g]
                value = p["prediction"]
                writer.writerow(
                    [
                        r["id"],
                        r["domain"],
                        r["kind"],
                        r["depth"],
                        len(r["texts"]),
                        r["query"],
                        g,
                        r["gold"],
                        "'" + value if value.lstrip().startswith(("=", "-", "+", "@")) else value,
                        r["keep"],
                        p["keep"],
                        p["correct"],
                        p["exact"],
                        p["lost"],
                        p["noise"],
                        r["audit"]["status"] if g != "P2" else "—",
                        r["bundle"]["status"] if g in GROUPS[-2:] else "—",
                    ]
                )
