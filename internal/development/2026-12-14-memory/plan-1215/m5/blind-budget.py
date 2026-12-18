"""隔离运行公开预算题的纯裁判，所有候选答案均由本文件合成。"""

from __future__ import annotations

import json
import logging
import sys
from importlib import import_module
from itertools import product
from pathlib import Path
from types import ModuleType
from typing import Any

DIRECTORY = Path(__file__).resolve().parents[5] / "benchmarks" / "memory_api"
CASE_ID = "cf-sets-budget"


def _load_protocol() -> tuple[ModuleType, ModuleType]:
    """在单独解释器里跳过包初始化、产品异常依赖与回放模块。"""
    if not sys.flags.isolated or not sys.flags.no_site or sys.flags.optimize:
        sys.exit("请用 python -X utf8 -IBS 运行，不要启用 -O。")
    assert "benchmarks" not in sys.modules
    for name, path in (("benchmarks", DIRECTORY.parent), ("benchmarks.memory_api", DIRECTORY)):
        package = ModuleType(name)
        package.__path__ = [str(path)]
        sys.modules[name] = package
    # 仅有效输入会继续进入裁判，异常类型占位让协议解析器不用加载产品包。
    errors = ModuleType("benchmarks.memory_api.errors")
    vars(errors).update(MemoryApiCaseError=ValueError, MemoryApiGoldError=ValueError)
    sys.modules[errors.__name__] = errors
    spec = import_module("benchmarks.memory_api.spec")
    judge = import_module("benchmarks.memory_api.judge")
    assert not any(name.split(".")[0] == "dmsa" for name in sys.modules)
    return spec, judge


def _budget(filename: str) -> dict[str, Any]:
    """只从公开文件解析指定题所在行。"""
    with (DIRECTORY / "data" / filename).open(encoding="utf-8") as stream:
        (line,) = (line for line in stream if f'"{CASE_ID}"' in line)
    data: dict[str, Any] = json.loads(line)
    assert data["case_id"] == CASE_ID
    return data


def _hits(text: str) -> dict[str, list[dict[str, str]]]:
    """生成最多一条合成命中，满足两种预算。"""
    return {"p_limit": [{"content": text}] if text else []}


def _check() -> None:
    """验证原标相互矛盾，并对一种独立替代口径做正负对照。"""
    spec, judge = _load_protocol()
    case = spec.parse_case(_budget("cases.jsonl"), CASE_ID)
    gold = spec.parse_case_gold(_budget("gold.jsonl"), CASE_ID)
    spec.match_gold([case], {CASE_ID: gold})
    assert case.left.adds == case.right.adds
    assert case.relation == "invariance"
    left, right = (side.searches[0]["request"] for side in (case.left, case.right))
    assert left["top_k"] == 1
    assert right == {**left, "top_k": 5}
    # 仅在内存中构造假设口径，换成专门问北京四月上限的任务。
    rule = spec.ProbeGold(required=(("650",),), forbidden_scoped=("500",))
    side = spec.SideGold({"p_limit": rule})
    alternative = spec.CaseGold(CASE_ID, "invariance", side, side)
    candidates = ("", "500 yuan", "650 yuan", "500 yuan. 650 yuan")
    singles = 0
    for first, second in product(candidates, repeat=2):
        pair = (_hits(first), _hits(second))
        original = judge.judge_case(case, gold, *pair)
        assert not original.passed
        if all(p.passed for p in original.probes):
            singles += 1
            assert [set(p.current_values) for p in original.probes] == [{"500"}, {"500", "650"}]
        revised = judge.judge_case(case, alternative, *pair)
        assert revised.passed is (first == second == "650 yuan")
    assert singles == 2
    logging.info("合成预算对照 16 组，原标单侧均通过 2 组、成对通过 0 组，假设口径通过 1 组。")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _check()
