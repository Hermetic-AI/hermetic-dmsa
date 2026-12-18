"""验收后只读诊断。单独检查核心已交付的原文能否通过共享相关性判断。"""

from __future__ import annotations

import json
import sys
from collections import Counter
from typing import Any
from zipfile import ZipFile

from benchmarks.repair_1216_review import M5, ROOT, STORE, digest, probes
from dmsa.memory.kernel.evidence_groups import relevant
from dmsa.memory.kernel.evidence_text import answer_facets
from dmsa.memory.kernel.relevance_intent import scoped_match
from dmsa.memory.kernel.support_spec_lexicon import query_specs

BATCH = "repair-1216c"
DATA = M5.parent.parent / BATCH
ARCHIVES = STORE / BATCH
FRESH = "74c937de612d6594720217afacfe5521b08f5a39bb10888e040257a20b317067"
Json = dict[str, Any]


def load() -> tuple[Json, Json]:
    """锁定本轮源码、归档和题面。只读既有判定，不读取金标或请求服务。"""
    approval = json.loads((DATA / "acceptance/approval.json").read_bytes())
    raw = (DATA / "fresh/cases.jsonl").read_bytes()
    assert digest(raw) == approval["inputs"][0]
    cases = [json.loads(line) for line in raw.splitlines()]
    with ZipFile(ARCHIVES / "product.zip") as z:
        snapshot = z.read("snapshot.json")
        assert digest(snapshot) == approval["new_snapshot"]
        for name, check in json.loads(snapshot).items():
            if name.startswith("src/"):
                assert digest((ROOT / name).read_bytes()) == check
    path = ARCHIVES / "fresh.zip"
    assert digest(path.read_bytes()) == FRESH
    arms = {}
    with ZipFile(path) as z:
        for arm in ("core_01_05", "core_02", "core_03"):
            result = json.loads(z.read(f"new_{arm}.json"))
            assert result["snapshot"] == approval["new_snapshot"]
            arms[arm] = probes({c["case_id"]: c for c in result["cases"]})
    return {case["case_id"]: case for case in cases}, arms


def inspect_lines(case: Json, point: Json) -> str:
    """逐行核对输入原件，给单条原文计算相关性。没有构造完整候选或补充上下文。"""
    side = case[point["side"]]
    raw = {m["content"] for a in side["adds"] for m in a["messages"]}
    (req,) = [p["request"] for p in side["searches"] if p["probe_id"] == point["probe_id"]]
    query = req["query"]
    specs = query_specs(query)
    lines = [line for line in point["text"].splitlines() if line.strip()]
    assert lines
    assert set(lines) <= raw
    if any(
        relevant({"text": line}, query, answer_facets(line, specs, query), specs) for line in lines
    ):
        return "any_relevant"
    if all(scoped_match(query, line) is False for line in lines):
        return "all_scope_rejected"
    return "no_relevance_match"


def diagnose() -> Json:
    """把正确变空与始终正确分开，比较两组的单条规则命中情况。"""
    cases, arms = load()
    groups: dict[str, Counter[str]] = {"empty": Counter(), "retained": Counter()}
    failures = {}
    for key, point in arms["core_01_05"].items():
        if point["verdict"] != "pass" or not point["required_total"]:
            continue
        second, third = (arms[name][key] for name in ("core_02", "core_03"))
        assert second["verdict"] == third["verdict"]
        assert second["hit_count"] == third["hit_count"]
        empty = second["hit_count"] == 0
        assert empty or second["verdict"] == "pass"
        case = cases[point["case_id"]]
        outcome = inspect_lines(case, point)
        groups["empty" if empty else "retained"][outcome] += 1
        if empty:
            failures[key] = [case["family"], outcome]
    assert sum(c.total() for c in groups.values()) == 120
    return {"official_score": None, "fresh_archive": FRESH, "groups": groups, "points": failures}


if __name__ == "__main__":
    if not __debug__:
        sys.exit("只读核对需要启用断言")
    sys.stdout.write(json.dumps(diagnose(), indent=2, ensure_ascii=False) + "\n")
