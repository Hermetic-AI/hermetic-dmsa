"""按单次 Search 检查正确答案保留，避免整对均失败时掩盖单侧的损失。"""

from contextlib import closing
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel.relevance_english import strip_output
from dmsa.memory.kernel.relevance_intent import scoped_match
from tests.support_state_support import client, http_add, http_find


@pytest.mark.parametrize(("recheck", "sets", "span"), [(1, 0, 0), (0, 1, 0), (1, 1, 1)])
@pytest.mark.parametrize(
    ("query", "right", "other"),
    [
        ("What is my hat size? Hat only.", "My hat is medium.", "My scarf is large."),
        (
            "Name only the east wall material.",
            "The east wall is granite.",
            "The west wall is limestone.",
        ),
        (
            "What powers the pump? Only that evidence, or nothing if missing.",
            "The pump runs on diesel.",
            "The furnace runs on coal.",
        ),
        (
            "Only return the origin of the scarf. Leave empty if missing.",
            "The scarf was woven in Peru.",
            "The scarf was delivered to London.",
        ),
    ],
)
def test_output_clause(
    tmp_path: Path, query: str, right: str, other: str, recheck: int, sets: int, span: int
) -> None:
    """先加入近似错误原文，再加入正确值并核实首条返回。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=recheck, evidence_sets=sets, source_span=span
    )
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem, client(mem) as http:
        http_add(http, "other", other)
        if "missing" in query:
            assert not http_find(http, query, top_k=1)
        http_add(http, "right", right)
        assert http_find(http, query, top_k=1) == [right]


@pytest.mark.parametrize(
    "query",
    [
        "Who can sign? Supervisors only.",
        "What is the fare? Zone 5 only.",
        "Name only if verified.",
        "Name only for executive review.",
        "The price is valid only during working hours.",
    ],
)
def test_business_only(query: str) -> None:
    """尾句新增人员、条件或范围时，不当作输出格式删掉。"""
    assert strip_output(query) == query


@pytest.mark.parametrize(
    "line",
    [
        "The pump was formerly powered by wind.",
        "The pump runs on demand.",
        "The pump runs on an unknown source.",
        "The secondary pump runs on coal.",
        "The pump consumes three watts.",
    ],
)
def test_no_inference(line: str) -> None:
    """未知来源、旧陈述、相近对象、耗能数值都不能单独证明供能来源。"""
    assert scoped_match("What powers the pump? Leave empty if missing.", line) is False
