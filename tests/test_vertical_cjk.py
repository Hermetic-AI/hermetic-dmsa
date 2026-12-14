"""CJK 判分与弃答覆盖度的正常、异常与边界行为."""

from __future__ import annotations

from benchmarks.vertical.cjk import (
    evidence_coverage,
    normalize,
    score_answer,
    should_abstain,
    token_f1,
    tokens,
)


def test_normalize_keeps_cjk_and_ascii() -> None:
    """正常路径：中文与 ASCII 词字符保留，标点与空白被删除."""
    assert normalize(" 工商管理！ ") == "工商管理"
    assert normalize("Target, 45 minutes.") == "target45minutes"


def test_tokens_splits_cjk_per_char() -> None:
    """正常路径：中文按单字、英文按词切分且保持顺序."""
    assert tokens("我在 Target 买书") == ["我", "在", "target", "买", "书"]


def test_token_f1_matches_chinese_answer() -> None:
    """正常路径：中文答案完全一致为 1，无重叠为 0."""
    assert token_f1("工商管理", "工商管理") == 1.0
    assert token_f1("工商管理", "计算机科学") == 0.0
    partial = token_f1("我是工商管理毕业的", "工商管理")
    assert 0.0 < partial < 1.0


def test_token_f1_handles_empty_side() -> None:
    """边界：任一侧为空时只有两侧都空才算一致."""
    assert token_f1("", "") == 1.0
    assert token_f1("", "工商管理") == 0.0
    assert token_f1("工商管理", "") == 0.0


def test_score_answer_takes_best_gold() -> None:
    """正常路径：多个可接受答案取最好的 substring 与 F1."""
    result = score_answer("我学的是工商管理专业", ["计算机", "工商管理"])
    assert result["substring"] is True
    assert result["f1"] > 0.0
    assert score_answer("UNKNOWN", ["工商管理"]) == {"substring": False, "f1": 0.0}


def test_evidence_coverage_and_gate() -> None:
    """正常路径：覆盖度随问题词项命中变化，低于阈值触发弃答."""
    assert evidence_coverage("我在哪买书", "你在 Target 买书") == 0.6
    assert evidence_coverage("我在哪买书", "") == 0.0
    abstain, coverage = should_abstain("我在哪买书", "[evidence 1]\n今天天气不错")
    assert abstain is True
    assert coverage < 0.5


def test_gate_without_blocks_abstains() -> None:
    """边界：没有任何证据块时必须弃答."""
    abstain, coverage = should_abstain("问题", "")
    assert abstain is True
    assert coverage == 0.0
