"""实验入口、权限和横评执行一致，默认仍读旧策略。"""

import asyncio

import httpx
import pytest

from benchmarks.comparison.retrieval import RetrievalAdapter
from dmsa.console.comparison.profiles import needs_models, profile
from dmsa.errors import ConsoleError


def test_profile() -> None:
    """默认不开实验，独立预精排也需要模型授权。"""
    assert profile({})["lexical"] == "cjk23"
    assert needs_models({"retrieval": profile({"reranker": "qwen3-8b-pre"})})
    assert not needs_models({"retrieval": profile({"lexical": "cjk23-joint"})})


def test_incompatible() -> None:
    """拒绝被纯向量绕过的分词实验以及成组交付后重排。"""
    for opts in (
        {"lexical": "cjk23-joint", "embedding": "qwen3-onnx"},
        {"reranker": "qwen3-8b-pre", "features": {"evidence_sets": 1}},
        {"reranker": "qwen3-8b-pre", "rsi": "shadow"},
    ):
        with pytest.raises(ConsoleError):
            profile(opts)


def test_adapter() -> None:
    """真实 SQLite 召回与完整编号优先，核对轨迹。"""

    async def run() -> None:
        async with httpx.AsyncClient() as client:
            adapter = RetrievalAdapter(
                {"connection": {"retrieval": {"lexical": "cjk23-joint"}}, "default_params": {}},
                client,
            )
            try:
                await adapter.ingest(
                    "u",
                    ["订单 AB-2046 由同事收取", "订单 AB-2048 已寄出"],
                    {"indices": [1, 2], "sessions": [1, 2]},
                )
                result = await adapter.search("u", "订单 ＡＢ－２０４８", {"top_k": 5})
                assert "2048" in result[0]
                stages = {e["stage"] for e in adapter.audit["stages"]}
                assert {"rank.fusion", "rank.before_time", "rank.delivery"} <= stages
            finally:
                await adapter.reset("u")

    asyncio.run(run())
