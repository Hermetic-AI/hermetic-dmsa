"""项目来源与增量回放的本地对照，核对所有响应和模拟预订动作。"""

from __future__ import annotations

import json
import sys
from contextlib import closing
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Any

from dmsa.memory import CodingMemory, CodingMemoryValidationError, SourceMessage
from dmsa.memory.kernel.views import EvidenceViews

SUBJECT = "青岚项目"


def _size(obj: object, seen: set[int]) -> int:
    """粗估缓存中的 Python 对象大小，共享对象只计一次。"""
    if id(obj) in seen:
        return 0
    seen.add(id(obj))
    total = sys.getsizeof(obj)
    if isinstance(obj, dict):
        total += sum(_size(k, seen) + _size(v, seen) for k, v in obj.items())
    elif isinstance(obj, (set, tuple, list)):
        total += sum(_size(item, seen) for item in obj)
    elif hasattr(obj, "__dict__"):
        total += _size(vars(obj), seen)
    return total


def _query(memory: CodingMemory, view: EvidenceViews) -> dict[str, Any]:
    return view.task_state(SUBJECT + "的地点", "trial", "", 5, memory.policy, None, None)


def _decision(result: dict[str, Any]) -> str:
    """合成读者只在有两份标明原件的同意记录时模拟预订。"""
    hits = result["data"]
    if len(hits) != 1 or hits[0].get("lineage", {}).get("declared_originals", 0) < 2:
        return "等待"
    return str(hits[0]["value"])


def run(memory: CodingMemory, copies: int = 150, repeats: int = 10) -> dict[str, Any]:
    """两个读者共用同一批写入。交替先后顺序，不调用外部模型。"""
    comparisons = 0
    stages: list[dict[str, Any]] = []
    if not 1 <= copies <= 234 or repeats < 1:
        raise CodingMemoryValidationError("invalid trial size")
    expected = [
        (["【原件 A】地点=北厅。"] + [f"【转发 F{i} 自 A】" for i in range(copies)], "等待"),
        (["【原件 B】地点=北厅。"], "北厅"),
        (["【撤回 A】"], "等待"),
        (["【原件 C】地点=南厅。"], "等待"),
        (["【撤回 B】"], "等待"),
        (["【原件 D】地点=南厅。"], "南厅"),
    ]
    for step, (bodies, action) in enumerate(expected):
        start = perf_counter_ns()
        memory.add(
            str(step), "trial", str(step), [SourceMessage("user", SUBJECT + b) for b in bodies]
        )
        add_us = (perf_counter_ns() - start) // 1000
        times: dict[str, list[int]] = {"rebuild": [], "incremental": []}
        work = []
        for i in range(repeats + 1):
            pair = {}
            order = list(times)
            if (i + step) % 2:
                order.reverse()
            for arm in order:
                view = memory.views if arm == "incremental" else EvidenceViews(memory.store)
                start = perf_counter_ns()
                pair[arm] = _query(memory, view)
                times[arm].append((perf_counter_ns() - start) // 1000)
            if pair["rebuild"] != pair["incremental"] or _decision(pair["incremental"]) != action:
                raise CodingMemoryValidationError(f"unexpected decision or evidence at {step}/{i}")
            comparisons += 1
            work.append(memory.views._task_cache.last_work.applied)
        if work != [len(bodies)] + [0] * repeats:
            raise CodingMemoryValidationError(f"unexpected event count at {step}")
        stages.append(
            {
                "step": step,
                "action": action,
                "add_us": add_us,
                "rows": copies + 1 + step,
                "events_applied": work,
                "cache_estimate_bytes": _size(memory.views._task_cache, set()),
                "first_read_us": {k: v[0] for k, v in times.items()},
                "repeat_median_us": {k: median(v[1:]) for k, v in times.items()},
                "total_read_us": {k: sum(v) for k, v in times.items()},
            }
        )
    return {
        "official_score": None,
        "reader": "synthetic-two-notice-rule",
        "exact_matches": comparisons,
        "cases": len(stages),
        "repeats": repeats,
        "stages": stages,
        "rebuild_events": sum(s["rows"] * (repeats + 1) for s in stages),
        "incremental_events": sum(sum(s["events_applied"]) for s in stages),
    }


def main() -> None:
    """在空白临时库上生成一份可复查的 JSON 记录。"""
    with TemporaryDirectory() as folder, closing(CodingMemory(Path(folder) / "trial.db")) as m:
        sys.stdout.write(json.dumps(run(m), ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
