"""同义检索和单句复用不可绕过原件核验或模型权限。"""

import asyncio
from typing import Any

import httpx
import pytest

from benchmarks.comparison.answer_evidence import DIRECT, foreign_only, reusable, verify
from benchmarks.comparison.embedding import CHAT
from benchmarks.comparison.evaluate import score
from dmsa.console.comparison.profiles import needs_models, profile
from dmsa.errors import ConsoleError
from dmsa.memory import SearchHit


@pytest.mark.parametrize(
    ("query", "doc", "exclude"),
    [
        ("我的会员等级？", "堂姐的会员等级是金卡。", True),
        ("我的自行车多重？", "邻居的自行车重九公斤。", True),
        ("我的房间号？", "室友的房间是201，我的房间是205。", False),
        ("我的设备是哪台？", "我用蓝色那台，黑色是朋友的。", False),
        ("同事的办公室在哪？", "同事的办公室在西楼。", False),
        ("我的同事的手机品牌？", "同事的手机是红米。", False),
        ("我的电脑在哪？", "电脑在同事的办公室。", False),
        ("我的电脑呢？", "同事的电脑在公司，我的电脑的电池坏了。", False),
        ("我的钥匙呢？", "钥匙在鞋柜。", False),
    ],
)
def test_owner(query: str, doc: str, exclude: bool) -> None:
    """明确所有权和混合主体分别处理。"""
    assert foreign_only(query, doc) is exclude


def test_permission() -> None:
    """不配向量时仍要求模型授权，拒绝派生组和集合。"""
    assert needs_models({"retrieval": profile({"reranker": DIRECT})})
    for opts in ({"extraction": "cascade"}, {"features": {"evidence_sets": 1}}, {"rsi": "shadow"}):
        with pytest.raises(ConsoleError):
            profile({"reranker": DIRECT, **opts})


@pytest.mark.parametrize(
    ("doc", "query"),
    [
        ("原来在上海。", "住哪"),
        ("今天改在杭州。此前在上海。", "住哪"),
        ("在北京。", "是否在北京"),
        ("会议室", "为什么换地点"),
    ],
)
def test_complex(doc: str, query: str) -> None:
    """复杂语境不能复用单句话。"""
    assert not reusable(doc, doc, query)


def test_complete() -> None:
    """摘录必须是完整短句。"""
    assert reusable("我坐地铁。", "我坐地铁。", "通勤方式")
    assert not reusable("我坐地铁。", "地铁", "通勤方式")


@pytest.mark.parametrize("kind", ["ok", "near", "counter", "forged"])
def test_direct(kind: str) -> None:
    """真实调用边界计数，伪造摘录报错，反例不交付。"""

    async def run() -> None:
        audit: dict[str, Any] = {}
        seen = []
        doc = "订单 KT-324 已到北京。"

        async def lookup() -> list[SearchHit]:
            pytest.fail("不应补查")

        def handler(request: httpx.Request) -> httpx.Response:
            import json

            seen.append(str(request.url))
            reply = {
                "quote": ["伪造" if kind == "forged" else doc],
                "sources": [1],
                "state": "unknown" if kind == "counter" else "supported",
            }
            return httpx.Response(200, json={"message": {"content": json.dumps(reply)}})

        q = "订单 KT-32 在哪" if kind == "near" else "订单 KT-324 在哪"
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            hits = await verify(c, q, [SearchHit("a", doc, 1)], lookup, audit, direct=True)
            result = await score(
                c,
                {"answer_model": CHAT},
                {"query": q, "ground_truth": "北京"},
                [h.content for h in hits],
                {},
                [],
                {"audit": audit},
            )
            assert (result["prediction"] == doc) == (kind == "ok")
            assert len(seen) == int(kind != "near")

    if kind == "forged":
        with pytest.raises(ConsoleError):
            asyncio.run(run())
    else:
        asyncio.run(run())


def test_failure_breakdown() -> None:
    """有依据却被拒与通过核验后答错分别计数。"""
    from benchmarks.comparison.verify_round import summarize

    rows: list[dict[str, Any]] = [
        {
            "mode": DIRECT,
            "state": state,
            "passed": False,
            "answerable": known,
            "calls": 1,
            "answer_calls": 0,
            "reused": False,
            "tokens": {"total": 20},
        }
        for state, known in [("conflict", True), ("supported", True), ("supported", False)]
    ]
    summary = summarize(rows)[DIRECT]
    assert summary["verification_false_refusal"] == 1
    assert summary["other_answerable_failure"] == 1
    assert summary["abstention_failure"] == 1
    assert summary["model_calls"] == 3
    assert summary["tokens"] == 60
    rows.append({**rows[0], "status": "failed"})
    partial = summarize(rows)[DIRECT]
    assert partial["errors"] == 1
    assert partial["passed"] == 0
    assert partial["verification_false_refusal"] == 1
    assert partial["model_calls"] is None
    assert partial["tokens"] is None
