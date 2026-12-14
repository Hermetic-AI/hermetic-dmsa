"""偏好内容词抽取的正常、模板边界与缺失输入测试."""

from __future__ import annotations

from benchmarks.vertical.preference_lexical import (
    content_overlap,
    content_terms,
    split_content_gold,
)


def test_split_content_gold_keeps_appreciate_and_preferred_sentences() -> None:
    """正常路径：also appreciate / preferred response 进入内容词偏好侧."""
    prefer, avoid = split_content_gold(
        "They would prefer hotels. They might also appreciate a rooftop pool. "
        "Preferred responses would mention the ocean view."
    )
    assert "rooftop pool" in prefer
    assert "ocean view" in prefer
    assert avoid == ""


def test_split_content_gold_avoid_takes_priority_over_prefer_marker() -> None:
    """边界：would not prefer 不能因包含 prefer 而同时进入正向侧."""
    prefer, avoid = split_content_gold(
        "They would not prefer basic hotels. They would not be interested in crowds."
    )
    assert prefer == ""
    assert "basic hotels" in avoid
    assert "crowds" in avoid


def test_content_terms_keep_concrete_preference_words() -> None:
    """正常路径：保留食材、活动等具体词，去掉评价模板元话语."""
    terms = content_terms(
        "The user would prefer quinoa and roasted vegetables, especially live music."
    )
    assert terms == {"quinoa", "roast", "vegetabl", "live", "music"}


def test_content_overlap_partial_and_full_recall() -> None:
    """正常路径：区分部分命中与全部命中，并保留命中词供审计."""
    gold = "quinoa roasted vegetables"
    partial = content_overlap("quinoa bowl", gold)
    assert partial["content_scorable"] is True
    assert partial["content_hits"] == ["quinoa"]
    assert partial["content_recall"] == round(1 / 3, 4)
    assert partial["content_all_terms_hit"] is False
    full = content_overlap("quinoa with roasted vegetables", gold)
    assert full["content_recall"] == 1.0
    assert full["content_all_terms_hit"] is True


def test_content_overlap_empty_input_is_unscorable() -> None:
    """异常/边界：空 gold 或空答案不能伪造零分母指标."""
    assert content_overlap("quinoa", "")["content_recall"] is None
    assert content_overlap("anything", "")["content_scorable"] is False
    empty_answer = content_overlap("", "quinoa")
    assert empty_answer["content_recall"] == 0.0
    assert empty_answer["content_hits"] == []


def test_template_only_gold_has_no_content_terms() -> None:
    """边界：只有 user/prefer/response 等模板词时不可判."""
    overlap = content_overlap(
        "generic response",
        "The user would prefer responses and suggestions with previous experience.",
    )
    assert overlap["content_terms"] == 0
    assert overlap["content_scorable"] is False
    assert overlap["content_recall"] is None
    assert overlap["content_all_terms_hit"] is False
