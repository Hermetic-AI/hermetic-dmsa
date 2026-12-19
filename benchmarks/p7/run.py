"""在 P6.1 原件上重放六组历史提案，新增两组仅共享完全相同的答题请求。"""

import json
from pathlib import Path

import httpx

from benchmarks.comparison import business_view, incremental
from benchmarks.p6.run import answer, normalize
from benchmarks.p7 import build
from benchmarks.p7.build import ROOT, cached, guard
from benchmarks.p61.data import GROUPS, check
from benchmarks.p61.results import load_rows
from benchmarks.p61.run import save, select
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

NEW = ("P7.1", "P7.2")


def replay(case: Json, path: Path) -> None:
    """用原始推理记录重算旧选择器，逐条校验顺序。"""
    old = {k: case[k] for k in ("audit", "bundle")}
    select(case["query"], case["texts"], case["fields"], old, path)
    if any(case[g]["keep"] != old[g]["keep"] for g in GROUPS):
        raise ConsoleError("旧结果无法重放 " + case["id"])


def score(keep: list[int], prediction: str, case: Json) -> Json:
    """对齐冻结的五项计分规则。"""
    gold = set(case["keep"])
    return {
        "prediction": prediction,
        "correct": normalize(prediction) == normalize(case["gold"]),
        "exact": set(keep) == gold,
        "lost": bool(gold - set(keep)),
        "noise": bool(set(keep) - gold),
    }


def evaluate(case: Json, events: list[Json], path: Path) -> None:
    """只在交付顺序改变时生成新答案，单题原子写盘。"""
    row: Json = {"id": case["id"], "answers": {}}
    if path.exists():
        row = json.loads(path.read_text("utf8"))
    plan = business_view.bind(case["query"], case["texts"], events, cached)
    row["plan"] = plan
    for group in NEW:
        rec = business_view.view(case["texts"], events, plan, group == "P7.2")
        key = ",".join(map(str, rec["keep"]))
        if key in case["answers"]:
            pred = case["answers"][key]
        else:
            if key not in row["answers"]:
                row["answers"][key] = answer(case["query"], [case["texts"][i] for i in rec["keep"]])
                save(path, row)
            pred = row["answers"][key]
        rec.update(score(rec["keep"], pred, case))
        row[group] = rec
    row["done"] = True
    save(path, row)


def main() -> None:
    """拒绝缺失或过期的索引。"""
    guard([Path(incremental.__file__), Path(build.__file__)], "build")
    guard([Path(business_view.__file__), Path(__file__)], "run")
    meta = check()
    folder = ROOT / "cases"
    folder.mkdir(exist_ok=True)
    index: dict[str, list[Json]] = {}
    for case in load_rows():
        if case["meta"] != meta:
            raise ConsoleError("基线变化")
        story = case["story"]
        if story not in index:
            data = json.loads((ROOT / "stories" / (story + ".json")).read_text("utf8"))
            index[story] = incremental.ingest(case["texts"], cached)
            if index[story] != data["events"]:
                raise ConsoleError("事件变化")
        replay(case, ROOT / "replay.json")
        for attempt in range(3):
            try:
                evaluate(case, index[story], folder / (case["id"] + ".json"))
                break
            except (httpx.HTTPError, ValueError, ConsoleError) as exc:
                if attempt == 2:
                    raise ConsoleError("评测中断 " + case["id"]) from exc


if __name__ == "__main__":
    main()
