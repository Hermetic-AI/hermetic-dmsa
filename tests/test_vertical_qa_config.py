"""问答臂到写入变体映射的正常、异常与边界测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical.qa_config import (
    DATED_ARMS,
    QA_ARMS,
    SEQUENCE_ARMS,
    parse_arm,
    variant_for_arm,
    variants_for,
)


def test_sequence_arms_have_distinct_variants() -> None:
    """正常路径：序号、日期、日期+序号使用各自独立的写入变体."""
    assert variant_for_arm("sparse_evidence") == "plain"
    assert variant_for_arm("sparse_evidence_sequence") == "sequence"
    assert variant_for_arm("sparse_evidence_dated") == "dated"
    assert variant_for_arm("sparse_evidence_dated_sequence") == "dated_sequence"
    assert "sparse_evidence_sequence" in QA_ARMS
    assert "sparse_evidence_dated_sequence" in QA_ARMS


def test_dated_and_sequence_groups_do_not_overlap_wrongly() -> None:
    """边界：组合臂同时属于日期组与序号组，纯序号臂不属于日期组."""
    assert "sparse_evidence_dated_sequence" in DATED_ARMS
    assert "sparse_evidence_dated_sequence" in SEQUENCE_ARMS
    assert "sparse_evidence_sequence" in SEQUENCE_ARMS
    assert "sparse_evidence_sequence" not in DATED_ARMS


def test_variants_for_deduplicates_shared_dated_variant() -> None:
    """正常路径：多个 dated 臂共享一次写入，不为每臂重复建库."""
    arms = (
        "sparse_evidence_dated",
        "sparse_evidence_dated_sorted",
        "sparse_evidence_gated",
    )
    assert variants_for(arms) == ["dated"]
    assert variants_for(
        ("sparse_evidence", "sparse_evidence_sequence", "sparse_evidence_dated_sequence")
    ) == ["dated_sequence", "plain", "sequence"]


def test_variants_for_no_memory_still_has_plain_library() -> None:
    """边界：no_memory/recency 保持 plain 变体，兼容既有行结构."""
    assert variants_for(("no_memory",)) == ["plain"]
    assert variant_for_arm("recency_evidence") == "plain"


def test_parse_arm_threshold_applies_to_sequence_arms() -> None:
    """异常/边界：序号臂同样支持门阈值后缀，非法值明确报错."""
    assert parse_arm("sparse_evidence_dated_sequence@0.7") == (
        "sparse_evidence_dated_sequence",
        0.7,
    )
    with pytest.raises(ValueError, match="invalid gate threshold"):
        parse_arm("sparse_evidence_sequence@bad")
