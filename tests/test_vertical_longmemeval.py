"""垂直领域检索层评测模块的正常、异常与边界行为."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.vertical.embedders import (
    OLLAMA_BASE_URL,
    OLLAMA_DIM,
    OLLAMA_MODEL,
    TeiEmbedder,
    make_embedder,
)
from benchmarks.vertical.longmemeval import (
    _metrics,
    evaluate_record,
    ingest_record,
    load_dataset,
    parse_day,
    recency_sessions,
    session_messages,
)
from dmsa.memory import CodingMemory


def _record() -> dict[str, Any]:
    """构造一个三会话的最小合成题."""
    return {
        "question_id": "synthetic01",
        "question_type": "single-session-user",
        "question": "Which airline did I say I always fly with?",
        "question_date": "2026/03/01 (Sun) 10:00",
        "answer_session_ids": ["s_gold"],
        "haystack_session_ids": ["s_noise1", "s_gold", "s_noise2"],
        "haystack_dates": [
            "2026/01/05 (Mon) 09:00",
            "2026/02/02 (Mon) 09:00",
            "2026/02/20 (Fri) 09:00",
        ],
        "haystack_sessions": [
            [
                {"role": "user", "content": "I need a hotel near the airport."},
                {"role": "assistant", "content": "Sure, here are options."},
            ],
            [
                {
                    "role": "user",
                    "content": "I always fly with Zephyr Air because of the lounges.",
                },
                {"role": "assistant", "content": "Noted."},
            ],
            [
                {"role": "user", "content": "What is the baggage allowance?"},
                {"role": "assistant", "content": "It depends on the fare."},
            ],
        ],
    }


def test_parse_day_parses_date_and_time() -> None:
    """正常路径：带星期的日期串能解析成可比较元组."""
    assert parse_day("2026/02/20 (Fri) 09:30") == (2026, 2, 20, 9, 30)
    assert parse_day("2026/02/20 (Fri)") == (2026, 2, 20, 0, 0)


def test_parse_day_returns_none_for_unparsable() -> None:
    """异常路径：无法解析的字符串必须返回 None，而不是猜测."""
    assert parse_day("not a date") is None
    assert parse_day(None) is None


def test_load_dataset_rejects_missing_fields(tmp_path: Path) -> None:
    """异常路径：缺字段的数据集必须报错并指出字段名."""
    path = tmp_path / "broken.json"
    path.write_text(json.dumps([{"question_id": "x"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="missing fields"):
        load_dataset(path)


def test_load_dataset_rejects_misaligned_haystack(tmp_path: Path) -> None:
    """边界：会话 id、日期、会话内容三者长度不一致时必须拒绝."""
    record = _record()
    record["haystack_dates"] = record["haystack_dates"][:2]
    path = tmp_path / "misaligned.json"
    path.write_text(json.dumps([record]), encoding="utf-8")
    with pytest.raises(ValueError, match="align"):
        load_dataset(path)


def test_load_dataset_rejects_empty_answer_ids(tmp_path: Path) -> None:
    """边界：没有证据会话的题无法计算召回，必须拒绝."""
    record = _record()
    record["answer_session_ids"] = []
    path = tmp_path / "no_gold.json"
    path.write_text(json.dumps([record]), encoding="utf-8")
    with pytest.raises(ValueError, match="answer_session_ids"):
        load_dataset(path)


def test_session_messages_skips_empty_and_non_dict() -> None:
    """边界：空内容与非字典轮次必须被跳过，角色缺失时回落到 user."""
    messages = session_messages(
        [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "   "},
            "not a dict",
            {"content": "no role"},
        ]
    )
    assert [m.role for m in messages] == ["user", "user"]
    assert messages[1].content == "no role"
    assert session_messages("not a list") == []


def test_recency_sessions_returns_latest_first() -> None:
    """正常路径：零成本基线按日期倒序返回会话."""
    assert recency_sessions(_record(), 2) == ["s_noise2", "s_gold"]


def test_ingest_record_date_prefix_adds_time_coordinate() -> None:
    """正常路径：date_prefix 写入后被检索到的切片必须自带会话日期."""
    memory = CodingMemory(":memory:")
    try:
        info = ingest_record(memory, "scope", _record(), chronological=True, date_prefix=True)
        assert info["n_sessions"] == 3
        assert info["reasons"]
        hits = memory.search("Zephyr Air", "scope", 3)
        assert any("[2026-02-02 09:00]" in hit.content for hit in hits)
    finally:
        memory.close()


def test_ingest_record_without_date_prefix_has_no_date() -> None:
    """边界：默认写入不带日期，证据里不应出现日期标签."""
    memory = CodingMemory(":memory:")
    try:
        ingest_record(memory, "scope", _record(), chronological=True)
        hits = memory.search("Zephyr Air", "scope", 3)
        assert all("[2026-" not in hit.content for hit in hits)
    finally:
        memory.close()


def test_ingest_record_sequence_prefix_adds_write_order() -> None:
    """正常路径：序号标签随切片保留，并按实际非空写入顺序递增."""
    memory = CodingMemory(":memory:")
    try:
        info = ingest_record(
            memory, "scope", _record(), chronological=True, sequence_prefix=True
        )
        assert info["sequence_prefix"] is True
        assert info["sequenced_sessions"] == 3
        assert info["write_sequence_last"] == 3
        hits = memory.search("Zephyr Air", "scope", 3)
        assert any("[seq=0002]" in hit.content for hit in hits)
        assert all("[2026-" not in hit.content for hit in hits)
    finally:
        memory.close()


def test_ingest_record_date_and_sequence_prefixes_compose() -> None:
    """边界：日期与序号可同时存在，空会话不占用序号."""
    record = _record()
    record["haystack_sessions"][2] = []
    memory = CodingMemory(":memory:")
    try:
        info = ingest_record(
            memory,
            "scope",
            record,
            chronological=True,
            date_prefix=True,
            sequence_prefix=True,
        )
        assert info["sequenced_sessions"] == 2
        assert info["write_sequence_last"] == 2
        hits = memory.search("Zephyr Air", "scope", 3)
        assert any("[2026-02-02 09:00] [seq=0002]" in hit.content for hit in hits)
    finally:
        memory.close()


def test_ingest_record_handles_duplicate_session_ids() -> None:
    """异常路径：重复 session id 在带日期前缀时不得触发幂等冲突."""
    record = _record()
    record["haystack_session_ids"] = ["s_gold", "s_gold", "s_noise1"]
    record["haystack_dates"] = [
        "2026/02/02 (Mon) 09:00",
        "2026/02/03 (Tue) 09:00",
        "2026/01/05 (Mon) 09:00",
    ]
    record["haystack_sessions"] = [
        record["haystack_sessions"][1],
        record["haystack_sessions"][1],
        record["haystack_sessions"][0],
    ]
    for prefix in (False, True):
        memory = CodingMemory(":memory:")
        try:
            info = ingest_record(
                memory, "scope", record, chronological=True, date_prefix=prefix
            )
            assert info["n_sessions"] == 3
            assert info["duplicated_request_ids"] == 1
            hits = memory.search("Zephyr Air", "scope", 5)
            assert any("session=s_gold" in hit.content for hit in hits)
        finally:
            memory.close()


def test_metrics_reports_any_and_all_recall() -> None:
    """正常路径：单证据看 any，多证据看 all，未命中时排名为 None."""
    ranked = ["a", "s_gold", "b"]
    single = _metrics(ranked, {"s_gold"}, (1, 2, 5))
    assert single["first_gold_rank"] == 2
    assert single["recall_any"] == {"1": False, "2": True, "5": True}
    assert single["recall_all"] == {"1": False, "2": True, "5": True}
    multi = _metrics(ranked, {"s_gold", "b"}, (2, 3))
    assert multi["recall_any"] == {"2": True, "3": True}
    assert multi["recall_all"] == {"2": False, "3": True}
    assert _metrics(["a"], {"s_gold"}, (1,))["first_gold_rank"] is None


def test_evaluate_record_retrieves_gold_session() -> None:
    """正常路径：唯一含答案词的会话必须被检索臂召回，且记录写入门控判定."""
    row = evaluate_record(_record(), top_ks=(1, 3), arms=("sparse", "recency"))
    assert row["n_sessions"] == 3
    assert row["n_chunks"] > 0
    assert row["admission_reasons"]
    sparse = row["arms"]["sparse"]
    assert "s_gold" in sparse["ranked"]
    assert sparse["recall_any"]["3"] is True
    assert row["arms"]["recency"]["ranked"][0] == "s_noise2"


def test_evaluate_record_rejects_unknown_arm() -> None:
    """异常路径：未知臂名必须显式报错，避免静默产出空结果."""
    with pytest.raises(ValueError, match="unknown arms"):
        evaluate_record(_record(), top_ks=(1,), arms=("dense",))


def test_evaluate_record_requires_embedder_for_hybrid() -> None:
    """异常路径：没有嵌入器时请求 hybrid 臂必须报错，而不是悄悄退化成稀疏."""
    with pytest.raises(ValueError, match="requires an embedder"):
        evaluate_record(_record(), top_ks=(1,), arms=("hybrid",))


def test_make_embedder_none_disables_dense_channel() -> None:
    """正常路径：none 显式关闭嵌入器."""
    assert make_embedder("none") is None


def test_make_embedder_ollama_uses_gpu_defaults() -> None:
    """正常路径：ollama 使用 nomic 默认端点、768 维与独立指纹."""
    embedder = make_embedder("ollama")
    assert isinstance(embedder, TeiEmbedder)
    assert embedder.base_url == OLLAMA_BASE_URL
    assert embedder.model == OLLAMA_MODEL
    assert embedder.dimension == OLLAMA_DIM
    assert embedder.fingerprint == f"tei:{OLLAMA_MODEL}:{OLLAMA_DIM}"


def test_make_embedder_ollama_honors_overrides() -> None:
    """边界：显式参数优先于 Ollama 默认值，避免维度错配."""
    embedder = make_embedder(
        "ollama", base_url="http://example:9", model="custom", dimension=12
    )
    assert isinstance(embedder, TeiEmbedder)
    assert embedder.base_url == "http://example:9"
    assert embedder.model == "custom"
    assert embedder.dimension == 12


def test_make_embedder_rejects_unknown_kind() -> None:
    """异常路径：未知嵌入器名字必须报错，不能静默退回 TEI."""
    with pytest.raises(ValueError, match="unknown embedder kind"):
        make_embedder("openai")


def test_tei_embedder_splits_batches_within_limits() -> None:
    """边界：超长输入必须按条数与字符预算切批，且不产生空批."""
    embedder = TeiEmbedder(base_url="http://127.0.0.1:1", model="m", dimension=8)
    items = ["x" * 5000] * 5
    batches = list(embedder._batches(items))
    assert all(batches)
    assert sum(len(batch) for batch in batches) == len(items)
    assert all(len(batch) <= 8 for batch in batches)
    assert all(sum(len(text) for text in batch) <= 12000 for batch in batches)
    assert embedder.embed_batch([]) == []
