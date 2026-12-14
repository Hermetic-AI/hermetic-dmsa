"""通用事实问答 judge 的正常、异常与边界行为."""

from __future__ import annotations

from benchmarks.vertical.qa_judge import (
    build_judge_prompt,
    is_abstention,
    judge_answer,
    parse_verdict,
)


def _call(verdict: str) -> str:
    return verdict


def test_judge_prompt_contains_question_golds_and_answer() -> None:
    """正常路径：提示里必须同时出现问题、参考答案与候选答案."""
    prompt = build_judge_prompt("在哪买书？", ["Target", "Walmart"], "在 Target")
    assert "在哪买书？" in prompt
    assert "- Target" in prompt
    assert "- Walmart" in prompt
    assert "在 Target" in prompt
    assert prompt.endswith("Verdict:")


def test_judge_prompt_handles_empty_golds() -> None:
    """边界：没有参考答案时不能产生空引用段."""
    prompt = build_judge_prompt("问题", [], "答案")
    assert "- (none)" in prompt


def test_judge_answer_parses_verdicts() -> None:
    """正常路径：CORRECT / INCORRECT 都要被解析成稳定判定词."""
    correct = judge_answer(lambda _s, _u: "CORRECT", "q", ["a"], "a")
    assert correct["verdict"] == "CORRECT"
    assert correct["verified"] is False
    wrong = judge_answer(lambda _s, _u: "incorrect, because ...", "q", ["a"], "b")
    assert wrong["verdict"] == "INCORRECT"


def test_judge_answer_marks_unparsed() -> None:
    """异常路径：模型没给判定词时必须落到 UNPARSED，而不是猜一个."""
    result = judge_answer(lambda _s, _u: "maybe?", "q", ["a"], "a")
    assert result["verdict"] == "UNPARSED"
    assert result["raw"] == "maybe?"


def test_judge_answer_skips_model_on_abstention() -> None:
    """边界：弃答不调用模型，直接记 ABSTAINED."""
    calls: list[str] = []

    def call(system: str, user: str) -> str:
        calls.append(user)
        return _call("CORRECT")

    result = judge_answer(call, "q", ["a"], "UNKNOWN")
    assert result["verdict"] == "ABSTAINED"
    assert calls == []


def test_is_abstention_covers_chinese_markers() -> None:
    """正常路径：英文与中文弃答标记都要识别，空串也算弃答."""
    assert is_abstention("UNKNOWN") is True
    assert is_abstention("未知") is True
    assert is_abstention("   ") is True
    assert is_abstention("工商管理") is False


def test_parse_verdict_accepts_chinese() -> None:
    """正常路径：中文「正确 / 错误」与英文一样可解析."""
    assert parse_verdict("正确") == "CORRECT"
    assert parse_verdict("错误，因为日期不符。") == "INCORRECT"
    assert parse_verdict("Incorrect.") == "INCORRECT"


def test_parse_verdict_prefers_first_explicit_marker() -> None:
    """边界：模型续写多个示例时，只取第一个 Verdict 标记，不被后文带偏."""
    raw = (
        "错误。参考答案是 2023 年。\n\n"
        "Question: another?\nCandidate answer: x\n\n"
        "Verdict: CORRECT\nReasoning: later example"
    )
    assert parse_verdict(raw) == "INCORRECT"
    marked = "Verdict: CORRECT\nReasoning: ...\nVerdict: INCORRECT"
    assert parse_verdict(marked) == "CORRECT"


def test_parse_verdict_unparsed_for_explanation_only() -> None:
    """异常路径：首行只有解释、没有判定词时返回 UNPARSED."""
    assert parse_verdict("0.3\nFeedback: missing entity") == "UNPARSED"
    assert parse_verdict("") == "UNPARSED"


def test_is_abstention_does_not_match_long_explanation() -> None:
    """边界：长答案里出现「不知道」不应被误判为弃答."""
    long_answer = "我查了相关记录。" + "并不是不知道具体日期，而是记录没有写明。" * 3
    assert is_abstention(long_answer) is False
    assert is_abstention("无法确定") is True
