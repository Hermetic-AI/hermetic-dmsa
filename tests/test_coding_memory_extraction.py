"""Coding memory 结果标签抽取：只认明确信号，不推断未知结果。"""

from __future__ import annotations

import pytest

from dmsa.memory import SourceMessage
from dmsa.memory.coding.extraction import extract


def test_negated_test_success_remains_unknown() -> None:
    """否定测试通过的描述不能标为成功。"""
    chunks = extract((SourceMessage("tool", "tests not passed"),))
    assert chunks[0].outcome == "unknown"


def test_assistant_outcome_labels_follow_explicit_claims() -> None:
    """assistant 的显式通过/失败文本也进入结果标签, 仅表示来源声称."""
    success = extract((SourceMessage("assistant", "验证：pytest 全部通过。"),))[0]
    assert success.outcome == "reported_success"
    failed = extract((SourceMessage("assistant", "旧会话尝试未通过验证。"),))[0]
    assert failed.outcome == "observed_failure"


@pytest.mark.parametrize(
    "text",
    ["no error occurred", "The exception was handled", "the build did not fail"],
)
def test_descriptive_or_negated_error_text_remains_unknown(text) -> None:
    """否定或描述性错误词不应成为观察到的失败证据。"""
    chunks = extract((SourceMessage("tool", text),))
    assert chunks[0].outcome == "unknown"


@pytest.mark.parametrize("text", ["Traceback (most recent call last):", "FAILED test_parser"])
def test_explicit_failure_signals_are_retained(text) -> None:
    """明确 traceback 与测试失败继续被标记。"""
    chunks = extract((SourceMessage("tool", text),))
    assert chunks[0].outcome == "observed_failure"
