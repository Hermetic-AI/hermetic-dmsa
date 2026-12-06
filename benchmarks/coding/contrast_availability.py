"""量化判别器在语料上的「相反对判定」可用性。

判别器（``dmsa.memory.kernel.selector.discriminate``）要产出一条诊断笔记，需要在同一个
``(check, phase)`` 组里找到**两个不同补丁给出不同判定**的成员对。本模块只读判别器诊断结果文件，
统计语料里有多少组真的具备这个条件，并按 :func:`benchmarks.coding.diagnostic_trace.trace_selector`
的判定式重算一遍接受/拒绝计数，与文件里记录的计数逐项核对。

为什么需要它：把「算法坏了」和「语料没有相反对样本」分开。算法本身在有相反对样本时能产出
（``tests/test_diagnostic_selector.py::test_opposite_observations_have_priority_only_for_bug_queries``
用合成历史证明了这一点），所以零产出的原因必须落在语料侧，并且要能被机器复核。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def _patch_key(member: dict[str, Any]) -> str:
    """成员的补丁标识；没有补丁的卡返回空串。"""
    return str(member.get("patch_chunk") or "")


def recount(group: dict[str, Any]) -> dict[str, int]:
    """按判定式重算一个组的接受数与两类拒绝数。

    判定式与 ``trace_selector`` 一致：成员必须有补丁、该补丁在本组内的判定集合必须唯一，
    且存在另一个补丁不同、判定不同、判定集合也唯一的成员。
    """
    members = group.get("members") or []
    verdicts: dict[str, set[str]] = {}
    for member in members:
        key = _patch_key(member)
        if key:
            verdicts.setdefault(key, set()).add(str(member.get("state")))
    accepted = rejected_verdicts = rejected_pair = 0
    for member in members:
        key = _patch_key(member)
        state = str(member.get("state"))
        if not key or len(verdicts[key]) != 1:
            rejected_verdicts += 1
            continue
        hit = any(
            _patch_key(other)
            and _patch_key(other) != key
            and str(other.get("state")) != state
            and len(verdicts[_patch_key(other)]) == 1
            for other in members
        )
        if hit:
            accepted += 1
        else:
            rejected_pair += 1
    return {
        "accepted": accepted,
        "rejected_by_verdict_uniqueness": rejected_verdicts,
        "rejected_by_no_opposite_pair": rejected_pair,
    }


def measure(data: dict[str, Any]) -> dict[str, Any]:
    """统计整份诊断结果的相反对可用性，并核对记录计数。"""
    totals = {
        "cases": 0,
        "groups": 0,
        "groups_two_patches": 0,
        "groups_two_states": 0,
        "groups_contrast_available": 0,
        "members": 0,
    }
    recount_totals = {
        "accepted": 0,
        "rejected_by_verdict_uniqueness": 0,
        "rejected_by_no_opposite_pair": 0,
    }
    recorded = dict.fromkeys(recount_totals, 0)
    per_repo: dict[str, dict[str, int]] = {}
    examples: list[dict[str, Any]] = []
    for case in data.get("cases", []):
        selector = case.get("selector") or {}
        groups = selector.get("groups") or []
        totals["cases"] += 1
        recorded["accepted"] += int(selector.get("n_accepted_pairs", 0))
        recorded["rejected_by_verdict_uniqueness"] += int(
            selector.get("n_rejected_by_verdict_uniqueness", 0)
        )
        recorded["rejected_by_no_opposite_pair"] += int(
            selector.get("n_rejected_by_no_opposite_pair", 0)
        )
        repo = str(case.get("repo"))
        bucket = per_repo.setdefault(repo, {"groups": 0, "contrast_available": 0, "two_patches": 0})
        for group in groups:
            totals["groups"] += 1
            bucket["groups"] += 1
            members = group.get("members") or []
            totals["members"] += len(members)
            two_patches = int(group.get("n_distinct_patches", 0)) >= 2
            two_states = len(group.get("states") or []) >= 2
            totals["groups_two_patches"] += int(two_patches)
            totals["groups_two_states"] += int(two_states)
            bucket["two_patches"] += int(two_patches)
            if two_patches and two_states:
                totals["groups_contrast_available"] += 1
                bucket["contrast_available"] += 1
                if len(examples) < 6:
                    examples.append(
                        {
                            "repo": repo,
                            "task": str(case.get("task"))[:7],
                            "noise": case.get("noise"),
                            "arm": case.get("arm"),
                            "check": group.get("check"),
                            "phase": group.get("phase"),
                            "states": group.get("states"),
                            "n_distinct_patches": group.get("n_distinct_patches"),
                        }
                    )
            for field, value in recount(group).items():
                recount_totals[field] += value
    return {
        "totals": totals,
        "recount": recount_totals,
        "recorded": recorded,
        "recount_matches_recorded": recount_totals == recorded,
        "per_repo": per_repo,
        "contrast_examples": examples,
    }


def run(output: Path, sources: list[Path]) -> dict[str, Any]:
    """对每份诊断结果做统计，并写出新的结果文件。"""
    if not sources:
        raise DMSAError("no diagnostic sources given")
    blocks = []
    for source in sources:
        data = json.loads(source.read_text("utf8"))
        measured = measure(data)
        blocks.append(
            {
                "source": str(source),
                "reader_root": data.get("reader_root"),
                "lab": data.get("lab"),
                "n_triggered_cases": data.get("n_triggered_cases"),
                "selector_gate_distribution": data.get("selector_gate_distribution"),
                "conditions_gate_distribution": data.get("conditions_gate_distribution"),
                **measured,
            }
        )
    payload = {
        "purpose": "量化判别器在语料上的相反对判定可用性",
        "requirement": (
            "产出诊断笔记需要同一个 (check, phase) 组里存在两个不同补丁且判定不同；"
            "groups_contrast_available 就是满足该条件的组数。"
        ),
        "algorithm_proof": (
            "算法在有相反对样本时能产出："
            "tests/test_diagnostic_selector.py::test_opposite_observations_have_priority_only_for_bug_queries"
        ),
        "sources": blocks,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    LOG.info("contrast availability written", output=str(output), sources=len(sources))
    return payload


def main() -> None:
    """按命令行统计若干诊断结果文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    run(args.output.resolve(), [p.resolve() for p in args.sources])


if __name__ == "__main__":
    main()
