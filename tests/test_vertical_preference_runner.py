"""在线偏好三级判分的 judge 路由测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical import qa_runner as qa_runner_module
from benchmarks.vertical.qa import evaluate_record


def test_preference_block_calls_judge_for_entity_mention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回归：实体命中不等于高置信 ALIGNED，不能跳过 judge."""
    calls: list[str] = []

    def fake(*_args: object, **_kwargs: object) -> dict[str, object]:
        calls.append("judge")
        return {"answer": "VERDICT: UNRELATED"}

    monkeypatch.setattr(qa_runner_module, "ask_ollama", fake)
    block = qa_runner_module._preference_block(
        "Adobe Premiere Pro advanced settings",
        "The user would prefer Adobe Premiere Pro. They might not prefer general tools.",
        "q",
        embedder=None,
        use_judge=True,
        ollama_url="http://127.0.0.1:1",
        model="none",
    )
    assert calls == ["judge"]
    assert "judge_skipped" not in block
    assert block["judge"]["verdict"] == "UNRELATED"
    assert block["judge"]["verdict_source"] == "judge"


def test_preference_block_calls_judge_for_uncertain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """边界：规则无法判定时仍调用 judge，并标记来源为模型."""

    def fake(*_args: object, **_kwargs: object) -> dict[str, object]:
        return {"answer": "VERDICT: UNRELATED"}

    monkeypatch.setattr(qa_runner_module, "ask_ollama", fake)
    block = qa_runner_module._preference_block(
        "generic advice",
        "The user would prefer advanced Adobe Premiere Pro settings.",
        "q",
        embedder=None,
        use_judge=True,
        ollama_url="http://127.0.0.1:1",
        model="none",
    )
    assert "judge_skipped" not in block
    assert block["judge"]["verdict"] == "UNRELATED"
    assert block["judge"]["verdict_source"] == "judge"


def _qa_record() -> dict[str, object]:
    """构造偏好判分用的最小问答记录."""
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


def test_preference_scoring_uses_full_raw_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常路径：偏好规则判分看完整输出，而不是只有引导语的首行."""
    record = _qa_record()
    record["question_type"] = "single-session-preference"
    record["answer"] = [
        "The user would prefer Adobe Premiere Pro resources. "
        "They may not prefer general video editing resources."
    ]

    def fake_ollama(*_args: object, **_kwargs: object) -> dict[str, object]:
        return {
            "answer": (
                "Here are some resources:\n- Adobe Premiere Pro advanced settings\n"
                "- general video editing channel"
            ),
            "seconds": 0.1,
            "prompt_tokens": 10,
            "eval_tokens": 20,
        }

    monkeypatch.setattr(qa_runner_module, "ask_ollama", fake_ollama)
    row = evaluate_record(
        record,
        arms=("sparse_evidence",),
        top_k=5,
        max_chars=200,
        ollama_url="http://127.0.0.1:1",
        model="none",
    )
    values = row["arms"]["sparse_evidence"]
    assert values["answer"] == "Here are some resources:"
    preference = values["preference"]
    assert preference["answer_field"] == "answer_raw"
    assert preference["rule"]["prefer_hit"] is True
    assert "adobe premiere pro" in preference["rule"]["prefer_hits"]


def test_preference_scoring_marks_abstained_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """边界：弃答时偏好判分使用 UNKNOWN，并标记 answer 字段."""
    record = _qa_record()
    record["question_type"] = "single-session-preference"
    record["answer"] = ["The user would prefer Delta flights."]
    row = evaluate_record(
        record,
        arms=("sparse_evidence_gated@0.99",),
        top_k=5,
        max_chars=200,
        ollama_url="http://127.0.0.1:1",
        model="none",
    )
    values = row["arms"]["sparse_evidence_gated@0.99"]
    preference = values["preference"]
    assert values["abstained"] is True
    assert preference["answer_field"] == "answer"
    assert preference["rule"]["prefer_hit"] is False
