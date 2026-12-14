"""弃答门的正常、异常与边界行为."""

from __future__ import annotations

from benchmarks.vertical.gate import (
    DEFAULT_MIN_COVERAGE,
    DEFAULT_MIN_HITS,
    content_terms,
    evidence_coverage,
    should_abstain,
    should_abstain_by_hits,
)


def test_content_terms_drops_stopwords_and_short_tokens() -> None:
    """正常路径：功能词与过短 token 必须被丢掉，只留实义词."""
    terms = content_terms("What airline do I always fly with?")
    assert "airline" in terms
    assert "what" not in terms
    assert "i" not in terms


def test_content_terms_normalizes_inflections() -> None:
    """正常路径：常见屈折变化必须归一到同一词干."""
    assert content_terms("prefers") == content_terms("prefer")
    assert content_terms("hotels") == content_terms("hotel")
    assert content_terms("tracking") == content_terms("track")


def test_content_terms_keeps_guarded_suffixes() -> None:
    """边界：ss/us 结尾不做去 s，避免 status→statu 这类误切."""
    assert content_terms("status") == {"status"}
    assert content_terms("class") == {"class"}


def test_evidence_coverage_counts_question_terms_present() -> None:
    """正常路径：覆盖度是问题实义词在证据中出现的比例（含轻量词形归一）."""
    question = "Which airline do I prefer?"
    assert evidence_coverage(question, "the user prefers Delta airline") == 1.0
    assert evidence_coverage(question, "the user prefers Delta") == 0.5
    assert evidence_coverage(question, "the user prefers hotels") == 0.5
    assert evidence_coverage(question, "") == 0.0


def test_evidence_coverage_without_content_terms_is_one() -> None:
    """边界：问题没有实义词时不能判成"证据无关"，返回 1.0."""
    assert evidence_coverage("what?", "anything") == 1.0


def test_should_abstain_on_empty_evidence() -> None:
    """异常路径：没有任何证据块时必须弃答."""
    abstain, coverage = should_abstain("Which airline do I prefer?", "")
    assert abstain is True
    assert coverage == 0.0


def test_should_abstain_respects_threshold() -> None:
    """正常路径：覆盖度低于阈值弃答，高于阈值放行."""
    question = "Which airline do I prefer?"
    weak = "[evidence 1]\nthe user prefers hotels"
    strong = "[evidence 1]\nthe user prefers Delta airline"
    assert should_abstain(question, weak, min_coverage=0.75)[0] is True
    assert should_abstain(question, strong, min_coverage=0.75)[0] is False
    assert DEFAULT_MIN_COVERAGE == 0.5


def test_should_abstain_when_blocks_below_minimum() -> None:
    """边界：证据块数量不足时即使覆盖度够也要弃答."""
    abstain, coverage = should_abstain(
        "Which airline do I prefer?",
        "[evidence 1]\nthe user prefers Delta airline",
        min_blocks=2,
    )
    assert abstain is True
    assert coverage == 1.0


def test_should_abstain_by_hits_uses_policy_minimum() -> None:
    """正常路径：命中数低于 min_evidence 时弃答，达到则放行."""
    assert should_abstain_by_hits([1, 2, 3]) == (True, 3)
    assert should_abstain_by_hits([1, 2, 3, 4]) == (False, 4)
    assert DEFAULT_MIN_HITS == 4


def test_should_abstain_by_hits_with_empty_and_override() -> None:
    """边界：空命中必弃答；阈值可覆盖."""
    assert should_abstain_by_hits([]) == (True, 0)
    assert should_abstain_by_hits([1], min_hits=1) == (False, 1)
