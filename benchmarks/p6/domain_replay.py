"""对同题同序原件复用四组基线，隔离 P3.4 与 P3.5。"""

from __future__ import annotations

import json
import time
from pathlib import Path

from benchmarks.comparison.domain_program import domain_view
from benchmarks.p6.control import read
from benchmarks.p6.domain_inputs import ENGINE, ROOT, baseline
from benchmarks.p6.refine import fingerprint
from benchmarks.p6.run import answer, normalize
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

BASE = ("P2", "P3", "P3.2", "P3.3")
NEW = ("P3.4", "P3.5")


def replay(case: Json, row: Json, bundle: Json) -> Json:
    """选择器只接收问题、授权原件、共享语义日志和提取结果。"""
    cache = {tuple(row[g]["keep"]): (row[g]["prediction"], g) for g in ("all", *BASE)}
    for name, trial in row.get("pilot", {}).items():
        cache.setdefault(tuple(trial["keep"]), (trial["prediction"], "pilot-" + name))
    result = {key: value for key, value in row.items() if key != "pilot"}
    for label in NEW:
        trace: Json = {}
        start = time.perf_counter()
        hidden = domain_view(
            case["query"], case["texts"], None, row["audit"], bundle, trace, label == "P3.5"
        )
        ms = 1000 * (time.perf_counter() - start)
        keep = tuple(i for i in case["texts"] if i not in hidden)
        if not keep:
            raise ConsoleError("不能清空所有原件")
        if keep in cache:
            pred, source = cache[keep]
        else:
            pred = answer(case["query"], [case["texts"][i] for i in keep])
            cache[keep] = (pred, label)
            source = ""
        target = set(case["keep"])
        result[label] = {
            "prediction": pred,
            "reused": source,
            "keep": list(keep),
            "trace": trace,
            "ms": ms,
            "correct": normalize(pred) == normalize(case["gold"]),
            "exact": set(keep) == target,
            "lost": bool(target - set(keep)),
            "noise": bool(set(keep) - target),
        }
    return result


def main() -> None:
    """旧组只读；输入或代码改变时禁止拼接两次运行。"""
    data, rows, signature = baseline()
    inputs = read(ROOT / "inputs.jsonl")
    if len(inputs) != len(data) or any(
        x["signature"] != signature or x["id"] != c["id"] for x, c in zip(inputs, data, strict=True)
    ):
        raise ConsoleError("字段提取未完成或不匹配")
    output = ROOT / "checked"
    output.mkdir(exist_ok=True)
    path = output / "paired.jsonl"
    pilot = ROOT / "paired.jsonl"
    if pilot.exists():
        for base, old_row in zip(rows, read(pilot), strict=True):
            if any(base[k] != old_row[k] for k in ("id", "sha", "model", "version")):
                raise ConsoleError("首轮数据不匹配")
            base["pilot"] = {label: old_row[label] for label in NEW}
    paths = [
        Path(__file__),
        ROOT / "inputs.jsonl",
        ENGINE / "domain_program.py",
        ENGINE / "layered_graph.py",
        Path(__file__).with_name("run.py"),
    ]
    if pilot.exists():
        paths.append(pilot)
    version = fingerprint(paths)
    old = read(path) if path.exists() else []
    if [r["id"] for r in old] != [c["id"] for c in data[: len(old)]] or any(
        r["domain_version"] != version for r in old
    ):
        raise ConsoleError("已有回放版本不符")
    with path.open("a", encoding="utf8") as f:
        for c, row, x in list(zip(data, rows, inputs, strict=True))[len(old) :]:
            result = replay(c, row, x["bundle"])
            result.update(domain_version=version, extract_seconds=x["seconds"], events=x["bundle"])
            f.write(json.dumps(result, ensure_ascii=False) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
