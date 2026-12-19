"""横评数字边界和引文交付回归。"""

import asyncio
import json
from typing import Any

import httpx
import pytest

from benchmarks.comparison.answer_evidence import verify
from benchmarks.comparison.evaluate import score
from benchmarks.comparison.grading import adopted, grade
from dmsa.memory import SearchHit


@pytest.mark.parametrize(
    ("text", "value", "match"),
    [
        ("二十五分钟", "十五分钟", False),
        ("25分钟", "二十五分钟", True),
        ("二十五分钟", "25分钟", True),
        ("二十五分钟", "二十五", True),
        ("两千零五元", "2005元", True),
        ("一百二元", "102元", False),
        ("一百零二元", "102元", True),
        ("编号二十五", "编号25", False),
        ("025分钟", "二十五分钟", False),
        ("不是二十五分钟", "25分钟", False),
        ("25分钟", "十五分钟", False),
        ("１２５元", "25元", False),
        ("三十五公里", "三十", False),
        ("12.5公里", "5公里", False),
        ("25分钟", "２５分钟", True),
        ("十一点", "一点", False),
        ("一百二十元", "二十元", False),
        ("不是十五分钟，是二十五分钟", "十五分钟", False),
        ("二十五分钟或十五分钟", "十五分钟", True),
    ],
)
def test_boundary(text: str, value: str, match: bool) -> None:
    """完整数字命中，部分数字不能单独算答案。"""
    assert adopted(text, [value]) is match


def test_ambiguity() -> None:
    """真正的互斥答案仍然判为歧义。"""
    case = {
        "rubric": {
            "required": [["二十五分钟"]],
            "forbidden": ["十五分钟"],
            "evidence": [1],
            "stale": [],
        }
    }
    for prediction, expected in [
        ("二十五分钟", True),
        ("十五分钟", False),
        ("二十五分钟或十五分钟", False),
    ]:
        result = grade(case, prediction, [prediction], [1])
        assert result
        assert result["passed"] is expected


def test_ordered_quotes() -> None:
    """多原件逆序引用时，交付引文与上下文仍逐条对应。"""

    async def run() -> None:
        audit: dict[str, Any] = {}
        docs = ["上周报名。学费三千元。", "地点东楼。周五开课。"]
        q = "学费多少，何时开课？"

        async def lookup() -> list[SearchHit]:
            pytest.fail("已有充分证据")

        def handler(request: httpx.Request) -> httpx.Response:
            if "verification" in audit and audit["verification"].get("state") == "supported":
                payload = json.loads(json.loads(request.content)["messages"][-1]["content"])
                assert payload == {
                    "query": q,
                    "memories": docs,
                    "verified_quotes": ["学费三千元", "周五开课"],
                }
                return httpx.Response(
                    200, json={"choices": [{"message": {"content": "三千元，周五。"}}]}
                )
            answer = {"state": "supported", "sources": [2, 1], "quote": ["周五开课", "学费三千元"]}
            return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            hits = await verify(
                client, q, [SearchHit(str(i), d, 1) for i, d in enumerate(docs)], lookup, audit
            )
            result = await score(
                client,
                {"answer_model": "unused"},
                {"query": q, "ground_truth": "不可发送"},
                [h.content for h in hits],
                {},
                [],
                {"audit": audit},
            )
            assert result["prediction"] == "三千元，周五。"
            assert audit["verification"]["answer_calls"] == 1

    asyncio.run(run())
