"""静态核验题面与手写判别词，仅使用输入原句作为逻辑例子。"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.memory_api import (
    CaseSpec,
    MemoryApiGoldError,
    ProbeGold,
    SideGold,
    SideSpec,
    judge_case,
    judge_probe,
    load_cases,
    load_gold,
    match_gold,
)
from benchmarks.memory_api.factors import single_factor

ROOT = Path(__file__).resolve().parent
Examples = dict[str, list[dict[str, Any]]]


def require(condition: bool, location: str) -> None:
    """带题号报告标注问题，优化模式下也执行。"""
    if not condition:
        raise MemoryApiGoldError(location)


def check_difference(case: CaseSpec) -> None:
    """增加逐字段检查，阻止改写内容时顺带修改提问、身份等信息。"""
    a, b = case.left, case.right
    delta = single_factor(a, b)
    require(delta["single"] and delta["factor"] != "identical", case.case_id)
    if a.adds == b.adds:
        require(a.searches != b.searches, case.case_id)
        require(len(a.searches) == len(b.searches) == 1, case.case_id)
        require(a.searches[0]["probe_id"] == b.searches[0]["probe_id"], case.case_id)
        return
    require(a.searches == b.searches, case.case_id)
    if len(a.adds) != len(b.adds):
        require(a.adds == b.adds[:-1], case.case_id)
        return
    for one, two in zip(a.adds, b.adds, strict=True):
        require({**one, "messages": two["messages"]} == two, case.case_id)
        for row in (one, two):
            (message,) = row["messages"]
            require(message == {"role": "user", "content": message["content"]}, case.case_id)


def examples(case: str, label: str, side: SideSpec, gold: SideGold) -> Examples:
    """确认必需词只指向一条原文，能在预算内同时提供，且违禁词会被拒绝。"""
    source = [item["messages"][0]["content"] for item in side.adds]
    result: Examples = {}
    for item in side.searches:
        key = item["probe_id"]
        req = item["request"]
        mark = gold.probes[key]
        tag = f"{case}/{label}/{key}"
        require(mark.allow_empty == (not mark.required), tag)
        require((mark.view == "historical") == ("known_at_revision" in req), tag)
        indices: set[int] = set()
        for group in (*mark.required, *mark.optional):
            # 逐句检查数字、单位和英文词界，不用简单的子串包含替代正式规则。
            token = ProbeGold(required=(group,))
            matches = [
                idx
                for idx, text in enumerate(source)
                if judge_probe(case, label, key, [{"content": text}], token).passed
            ]
            require(len(matches) == 1, f"{tag} {group} 缺失或不唯一")
            require(
                not judge_probe(case, label, key, [{"content": req["query"]}], token).passed,
                f"{tag} 提问已经包含判别词",
            )
            pos = matches[0]
            record = side.adds[pos]
            require(pos < req.get("known_at_revision", len(source)), tag)
            require((record["user_id"], record["repo"]) == (req["user_id"], req["repo"]), tag)
            if group in mark.required:
                indices.add(pos)
        require(len(indices) <= req["top_k"], f"{tag} 必需证据超出预算")
        witness = [{"content": source[i]} for i in sorted(indices)]
        result[key] = witness
        for text in (*mark.forbidden_current, *mark.forbidden_foreign, *mark.forbidden_scoped):
            bad = judge_probe(case, label, key, [*witness, {"content": text}], mark)
            require(not bad.passed, f"{tag} 误收 {text}")
            require(bool(bad.stale_leaks or bad.scope_violations or bad.foreign_leaks), tag)
        if mark.allow_empty:
            for text in source:
                require(not judge_probe(case, label, key, [{"content": text}], mark).passed, tag)
        else:
            for idx in range(len(witness)):
                missing = witness[:idx] + witness[idx + 1 :]
                require(not judge_probe(case, label, key, missing, mark).passed, tag)
            for text in mark.limit_tokens:
                clipped = [{"content": x["content"].replace(text, "")} for x in witness]
                require(not judge_probe(case, label, key, clipped, mark).passed, tag)
    return result


def main() -> None:
    """核对正式数据协议、关系和单因素，不执行任何检索。"""
    cases = load_cases(ROOT / "cases.jsonl")
    answers = load_gold(ROOT / "gold.jsonl")
    match_gold(cases, answers)
    counts = Counter(case.family for case in cases)
    require(len(counts) == 12 and set(counts.values()) == {20}, "题族规模异常")
    for case in cases:
        check_difference(case)
        gold = answers[case.case_id]
        left = examples(case.case_id, "left", case.left, gold.left)
        right = examples(case.case_id, "right", case.right, gold.right)
        require(judge_case(case, gold, left, right).passed, f"{case.case_id} 原文与预期不符")
        if case.relation != "invariance":
            require(not judge_case(case, gold, right, left).passed, f"{case.case_id} 两侧可互换")


if __name__ == "__main__":
    main()
