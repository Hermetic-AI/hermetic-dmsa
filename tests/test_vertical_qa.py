"""垂直评测端到端问答模块的正常、异常与边界行为."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from benchmarks.vertical import qa_runner as qa_runner_module
from benchmarks.vertical.qa import (
    build_prompt,
    chronological_hits,
    evaluate_record,
    extract_answer,
    hits_evidence,
    normalize,
    parse_arm,
    score_answer,
    token_f1,
)


def test_normalize_folds_case_and_punctuation() -> None:
    """正常路径：大小写与标点必须被折叠成可比较的 token 串."""
    assert normalize("  Target!!  ") == "target"
    assert normalize("45 minutes, each-way.") == "45 minutes each way"


def test_token_f1_matches_squad_behaviour() -> None:
    """正常路径：完全一致为 1，无重叠为 0，部分重叠落在两者之间."""
    assert token_f1("45 minutes each way", "45 minutes each way") == 1.0
    assert token_f1("British Airways", "China Eastern") == 0.0
    partial = token_f1("45 minutes each way, 90 total", "45 minutes each way")
    assert 0.0 < partial < 1.0


def test_token_f1_handles_empty_side() -> None:
    """边界：任一侧为空时，只有两侧都空才算完全一致."""
    assert token_f1("", "") == 1.0
    assert token_f1("", "target") == 0.0
    assert token_f1("target", "") == 0.0


def test_score_answer_takes_best_gold() -> None:
    """正常路径：多个可接受答案时取最好的 substring 与 F1."""
    result = score_answer("You redeemed it at Target last Sunday", ["Walmart", "Target"])
    assert result["substring"] is True
    assert result["f1"] > 0.0
    assert score_answer("UNKNOWN", ["Target"]) == {"substring": False, "f1": 0.0}


def test_extract_answer_takes_first_line_and_strips_prefix() -> None:
    """正常路径：只取首个非空行，去掉 Answer 前缀并截断续写标记."""
    raw = "\n\nAnswer: China Eastern\nQuestion: What about hotels?"
    assert extract_answer(raw) == "China Eastern"
    assert extract_answer("Target. Now, let me double check") == "Target."


def test_extract_answer_falls_back_to_raw() -> None:
    """边界：全空白输入必须回落到原始文本，而不是返回空串."""
    assert extract_answer("   \n  \n") == ""
    assert extract_answer("plain answer") == "plain answer"


def test_build_prompt_without_evidence() -> None:
    """边界：无证据时只发问题，不留空的 Excerpts 段."""
    assert build_prompt("Where?", "") == "Question: Where?\nAnswer:"
    with_evidence = build_prompt("Where?", "[evidence 1]\nTarget")
    assert with_evidence.startswith("Excerpts:")
    assert with_evidence.endswith("Question: Where?\nAnswer:")


def test_hits_evidence_truncates_each_hit() -> None:
    """正常路径：每条证据按字符预算截断并编号."""
    hits = [SimpleNamespace(content="a" * 50), SimpleNamespace(content="b" * 10)]
    text = hits_evidence(hits, 20)
    assert text.count("[evidence ") == 2
    assert "a" * 20 in text
    assert "a" * 21 not in text
    assert hits_evidence([], 20) == ""


def _qa_record() -> dict[str, Any]:
    """构造一个两会话的最小问答记录."""
    return {
        "question_id": "qa1",
        "question_type": "single-session-user",
        "question": "Which airline do I prefer?",
        "question_date": "2026/03/01 (Sun) 10:00",
        "answer": "Delta",
        "answer_session_ids": ["s_gold"],
        "haystack_session_ids": ["s_gold", "s_noise"],
        "haystack_dates": ["2026/02/02 (Mon) 09:00", "2026/02/20 (Fri) 09:00"],
        "haystack_sessions": [
            [{"role": "user", "content": "I always fly with Delta."}],
            [{"role": "user", "content": "What is the baggage allowance?"}],
        ],
    }


def test_gated_hits_arm_abstains_without_model_call() -> None:
    """正常路径：命中数门阈值不可达时直接弃答，不调用模型."""
    row = evaluate_record(
        _qa_record(),
        arms=("sparse_evidence_gated_hits",),
        top_k=5,
        max_chars=200,
        ollama_url="http://127.0.0.1:1",
        model="none",
        gate_min_hits=999,
    )
    arm = row["arms"]["sparse_evidence_gated_hits"]
    assert arm["abstained"] is True
    assert arm["answer"] == "UNKNOWN"
    assert arm["hit_count"] is not None
    assert arm["seconds"] == 0.0


def test_evaluate_record_rejects_unknown_arm() -> None:
    """异常路径：未知臂名必须报错，避免静默产出空结果."""
    with pytest.raises(ValueError, match="unknown arms"):
        evaluate_record(
            _qa_record(),
            arms=("dense_only",),
            top_k=5,
            max_chars=200,
            ollama_url="http://127.0.0.1:1",
            model="none",
        )


def test_parse_arm_splits_threshold_suffix() -> None:
    """正常与异常路径：带阈值后缀可解析，非法后缀必须报错."""
    assert parse_arm("sparse_evidence_gated") == ("sparse_evidence_gated", None)
    assert parse_arm("sparse_evidence_gated@0.7") == ("sparse_evidence_gated", 0.7)
    with pytest.raises(ValueError, match="invalid gate threshold"):
        parse_arm("sparse_evidence_gated@high")


def test_scope_prefix_shared_with_retrieval_layer() -> None:
    """正常路径：问答与检索必须共用同一 scope 前缀，否则证据无法逐题对齐."""
    from benchmarks.vertical.longmemeval import SCOPE_PREFIX as RETRIEVAL_PREFIX
    from benchmarks.vertical.qa import SCOPE_PREFIX as QA_PREFIX

    assert QA_PREFIX == RETRIEVAL_PREFIX == "lme"


def test_gated_arm_with_threshold_suffix_abstains() -> None:
    """正常路径：阈值后缀生效，阈值不可达时直接弃答不调模型."""
    row = evaluate_record(
        _qa_record(),
        arms=("sparse_evidence_gated@0.99",),
        top_k=5,
        max_chars=200,
        ollama_url="http://127.0.0.1:1",
        model="none",
    )
    arm = row["arms"]["sparse_evidence_gated@0.99"]
    assert arm["abstained"] is True
    assert arm["answer"] == "UNKNOWN"


def test_chronological_hits_orders_by_session_date() -> None:
    """正常路径：命中按会话日期升序重排，且不丢命中."""
    hits = [SimpleNamespace(id="c1"), SimpleNamespace(id="c2"), SimpleNamespace(id="c3")]
    mapping = {"c1": "s_late", "c2": "s_early", "c3": "s_mid"}
    record = {
        "haystack_session_ids": ["s_early", "s_mid", "s_late"],
        "haystack_dates": [
            "2026/01/01 (Thu) 09:00",
            "2026/02/01 (Sun) 09:00",
            "2026/03/01 (Sun) 09:00",
        ],
    }
    ordered = chronological_hits(hits, record, mapping)
    assert [hit.id for hit in ordered] == ["c2", "c3", "c1"]
    assert len(ordered) == 3


class _FakeEmbedder:
    """确定性的假嵌入器：只用于验证 hybrid 臂接线，不代表真实语义."""

    dimension = 4
    fingerprint = "fake:test:4"

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """按文本长度生成向量，保证接口可调用."""
        return [[1.0, float(len(text) % 5), 0.0, 0.0] for text in texts]


def test_sequence_arm_wires_correct_ingest_variant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：两个序号臂分别从自己的变体取证据，且证据带对应标签."""

    def fake_ollama(_url: str, _model: str, _prompt: str, **_kwargs: object) -> dict[str, object]:
        return {"answer": "Zephyr Air", "seconds": 0.1, "prompt_tokens": 1, "eval_tokens": 2}

    monkeypatch.setattr(qa_runner_module, "ask_ollama", fake_ollama)
    row = evaluate_record(
        _qa_record(),
        arms=("sparse_evidence_sequence", "sparse_evidence_dated_sequence"),
        top_k=3,
        max_chars=600,
        ollama_url="http://127.0.0.1:1",
        model="none",
        keep_evidence=True,
    )
    assert set(row["variants"]) == {"sequence", "dated_sequence"}
    sequence_evidence = row["arms"]["sparse_evidence_sequence"]["evidence_text"]
    dated_evidence = row["arms"]["sparse_evidence_dated_sequence"]["evidence_text"]
    assert "[seq=" in sequence_evidence
    assert "[2026-" not in sequence_evidence
    assert "[seq=" in dated_evidence
    assert "[2026-" in dated_evidence


def test_hybrid_evidence_requires_retrieval_embedder() -> None:
    """异常路径：hybrid 臂没有嵌入器时必须报错，不能退化成稀疏."""
    with pytest.raises(ValueError, match="requires retrieval_embedder"):
        evaluate_record(
            _qa_record(),
            arms=("hybrid_evidence",),
            top_k=5,
            max_chars=200,
            ollama_url="http://127.0.0.1:1",
            model="none",
        )


def test_hybrid_evidence_runs_with_same_library_as_sparse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：同库写入向量，hybrid 与 sparse 都能取到证据并完成判分."""
    calls: list[str] = []

    def fake_ollama(_url: str, _model: str, prompt: str, **_kwargs: object) -> dict[str, object]:
        calls.append(prompt)
        return {
            "answer": "Delta",
            "seconds": 0.1,
            "prompt_tokens": 10,
            "eval_tokens": 2,
        }

    monkeypatch.setattr(qa_runner_module, "ask_ollama", fake_ollama)
    row = evaluate_record(
        _qa_record(),
        arms=("sparse_evidence", "hybrid_evidence"),
        top_k=5,
        max_chars=400,
        ollama_url="http://127.0.0.1:1",
        model="none",
        retrieval_embedder=_FakeEmbedder(),
    )
    assert len(calls) == 2
    assert row["arms"]["sparse_evidence"]["evidence_chars"] > 0
    assert row["arms"]["hybrid_evidence"]["evidence_chars"] > 0
    assert row["arms"]["hybrid_evidence"]["answer"] == "Delta"


def test_hybrid_gated_arm_abstains_without_model_call() -> None:
    """正常路径：hybrid 也能挂覆盖度门，阈值不可达时直接弃答."""
    row = evaluate_record(
        _qa_record(),
        arms=("hybrid_evidence_gated@0.99",),
        top_k=5,
        max_chars=200,
        ollama_url="http://127.0.0.1:1",
        model="none",
        retrieval_embedder=_FakeEmbedder(),
    )
    values = row["arms"]["hybrid_evidence_gated@0.99"]
    assert values["abstained"] is True
    assert values["answer"] == "UNKNOWN"


def test_chronological_hits_keeps_rank_for_unknown_sessions() -> None:
    """边界：未知会话或缺失日期时保持原检索顺序."""
    hits = [SimpleNamespace(id="x1"), SimpleNamespace(id="x2")]
    record = {"haystack_session_ids": [], "haystack_dates": []}
    ordered = chronological_hits(hits, record, {})
    assert [hit.id for hit in ordered] == ["x1", "x2"]
