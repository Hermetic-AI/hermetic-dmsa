"""证据合表联合校验的正常、异常与边界行为测试（方案 §2.5）.

覆盖: 正常合表返回校验摘要、重复键拒绝、缺题拒绝、排名不符拒绝、
证据摘要不符拒绝、无指纹字段时的降级放行。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from benchmarks.vertical.evidence_join import (
    EvidenceJoinError,
    join_validate,
    read_evidence,
    verify_evidence_digest,
)


def qa_row(qid: str, arm: str) -> dict[str, object]:
    """构造一行 QA 记录."""
    return {"question_id": qid, "arms": {arm: {"substring": True}}}


def evidence_row(qid: str, arm: str, ranked: list[str] | None = None) -> dict[str, object]:
    """构造一行证据记录, ranked_sessions 模拟证据构建时的检索排名."""
    return {"question_id": qid, "arm": arm, "evidence": "text", "ranked_sessions": ranked}


def retrieval_row(qid: str, arm: str, ranked: list[str] | None) -> dict[str, object]:
    """构造一行检索落盘记录."""
    return {"question_id": qid, "arms": {arm: {"ranked": ranked}}}


def test_join_validate_passes_consistent_inputs() -> None:
    """正常路径: 同源同排名的输入合表通过, 摘要给出交叉核对数量."""
    rows = [qa_row("q1", "hybrid_evidence"), qa_row("q2", "hybrid_evidence")]
    evidence = {
        ("q1", "hybrid_evidence"): evidence_row("q1", "hybrid_evidence", ["s1", "s2"]),
        ("q2", "hybrid_evidence"): evidence_row("q2", "hybrid_evidence", ["s3"]),
    }
    retrieval = {
        "q1": retrieval_row("q1", "hybrid", ["s1", "s2"]),
        "q2": retrieval_row("q2", "hybrid", ["s3"]),
    }
    summary = join_validate(
        rows, evidence, retrieval, arm="hybrid_evidence", retrieval_arm="hybrid"
    )
    assert summary["n_rankings_crosschecked"] == 2
    assert summary["n_evidence_rows"] == 2


def test_join_validate_missing_question_rejects() -> None:
    """异常路径: QA 行有该臂但证据缺行时拒绝, 报告缺失题号."""
    rows = [qa_row("q1", "arm"), qa_row("q_missing", "arm")]
    evidence = {("q1", "arm"): evidence_row("q1", "arm")}
    with pytest.raises(EvidenceJoinError, match="q_missing"):
        join_validate(rows, evidence, {}, arm="arm", retrieval_arm="arm")


def test_join_validate_ranking_mismatch_rejects() -> None:
    """异常路径: 证据排名与检索落盘不符时拒绝, 说明两份文件不同源."""
    rows = [qa_row("q1", "arm")]
    evidence = {("q1", "arm"): evidence_row("q1", "arm", ["s9", "s8"])}
    retrieval = {"q1": retrieval_row("q1", "arm", ["s1", "s2"])}
    with pytest.raises(EvidenceJoinError, match="ranking differs"):
        join_validate(rows, evidence, retrieval, arm="arm", retrieval_arm="arm")


def test_join_validate_without_reference_ranking_skips_crosscheck() -> None:
    """边界条件: 检索落盘没有该臂的 ranked 字段时不做交叉核对, 也不误报."""
    rows = [qa_row("q1", "arm")]
    evidence = {("q1", "arm"): evidence_row("q1", "arm", ["s1"])}
    retrieval = {"q1": retrieval_row("q1", "other_arm", ["s1"])}
    summary = join_validate(rows, evidence, retrieval, arm="arm", retrieval_arm="arm")
    assert summary["n_rankings_crosschecked"] == 0


def test_fingerprint_match_is_counted() -> None:
    """正常路径: 证据行与检索落盘的嵌入指纹一致时计入核对覆盖."""
    rows = [qa_row("q1", "arm")]
    evidence = {
        ("q1", "arm"): {**evidence_row("q1", "arm"), "embedding_fingerprint": "qwen3-tei"}
    }
    summary = join_validate(
        rows, evidence, {}, arm="arm", retrieval_arm="arm", embedding_fingerprint="qwen3-tei"
    )
    assert summary["n_fingerprints_checked"] == 1
    assert summary["n_fingerprints_unstamped"] == 0


def test_fingerprint_mismatch_rejects_cross_embedding_join() -> None:
    """异常路径（方案 §2.5）: 证据与检索来自不同嵌入模型时拒绝合表."""
    rows = [qa_row("q1", "arm")]
    evidence = {
        ("q1", "arm"): {**evidence_row("q1", "arm"), "embedding_fingerprint": "nomic"}
    }
    with pytest.raises(EvidenceJoinError, match="fingerprint mismatch"):
        join_validate(
            rows, evidence, {}, arm="arm", retrieval_arm="arm",
            embedding_fingerprint="qwen3-tei",
        )


def test_fingerprint_absent_on_either_side_is_reported_not_assumed() -> None:
    """边界条件: 任一侧缺指纹时计入未核对覆盖, 不冒充已核对."""
    rows = [qa_row("q1", "arm"), qa_row("q2", "arm")]
    evidence = {
        ("q1", "arm"): evidence_row("q1", "arm"),
        ("q2", "arm"): {**evidence_row("q2", "arm"), "embedding_fingerprint": "qwen3-tei"},
    }
    summary = join_validate(
        rows, evidence, {}, arm="arm", retrieval_arm="arm", embedding_fingerprint="qwen3-tei"
    )
    assert summary["n_fingerprints_checked"] == 1
    assert summary["n_fingerprints_unstamped"] == 1
    summary = join_validate(rows, evidence, {}, arm="arm", retrieval_arm="arm")
    assert summary["n_fingerprints_checked"] == 0
    assert summary["n_fingerprints_unstamped"] == 0  # 检索侧未声明时整个维度不核对


def test_read_evidence_rejects_duplicate_keys(tmp_path: Path) -> None:
    """异常路径: 同一 (question_id, arm) 出现两行时拒绝, 不再静默覆盖."""
    path = tmp_path / "ev.jsonl"
    lines = [
        json.dumps(evidence_row("q1", "arm")),
        json.dumps(evidence_row("q2", "arm")),
        json.dumps({**evidence_row("q1", "arm"), "evidence": "different"}),
    ]
    path.write_text("\n".join(lines), encoding="utf8")
    with pytest.raises(EvidenceJoinError, match="duplicate evidence row"):
        read_evidence(path)


def test_verify_evidence_digest_mismatch_rejects(tmp_path: Path) -> None:
    """异常路径: 元数据声明的证据摘要与文件实际摘要不符时拒绝."""
    path = tmp_path / "ev.jsonl"
    path.write_text("{}\n", encoding="utf8")
    assert verify_evidence_digest(path, {}) is True
    good = {"evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    assert verify_evidence_digest(path, good) is True
    with pytest.raises(EvidenceJoinError, match="digest mismatch"):
        verify_evidence_digest(path, {"evidence_sha256": "0" * 64})
