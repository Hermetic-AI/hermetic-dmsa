"""证据合表前的联合校验: 重复键、缺题、排名不符、指纹不符直接拒绝.

对应 ``AGENT_MEMORY_FRONTIER_PLAN_2026-12-12.md`` §2.5:「文本评测混用了两种向量
模型」. 事故根因是 ``delivery_loss`` 只按 (question_id, arm) 建索引且后读行静默
覆盖先读行, 证据与回答来自 Qwen3、入选判断却取自 nomic 检索文件, 两套排名被当成
同一次运行合表. 本模块在合表前做四类校验:

1. 重复键: 同一 (question_id, arm) 出现多行 → 拒绝, 不再静默覆盖;
2. 缺题: QA 行有该臂但证据文件没有对应行 → 拒绝并列出缺失题号;
3. 排名不符: 证据行的 ``ranked_sessions`` 与检索落盘对应臂的 ``ranked`` 不一致
   → 拒绝 (证明两份文件不是同一次检索运行);
4. 指纹不符: QA 元数据声明的 ``evidence_sha256`` 与证据文件实际摘要不一致 → 拒绝.

任一校验失败都抛 :class:`EvidenceJoinError`, 阻断本轮报表发布; 不再产出
「看起来完整但混用来源」的结果文件.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError


class EvidenceJoinError(DMSAError):
    """证据合表校验失败: 输入文件不是同一次运行的完整一致快照."""


def read_evidence(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """按 (question_id, arm) 索引证据行; 重复键直接拒绝而不是覆盖."""
    index: dict[tuple[str, str], dict[str, Any]] = {}
    with path.open(encoding="utf8") as handle:
        for lineno, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            key = (str(row["question_id"]), str(row["arm"]))
            if key in index:
                raise EvidenceJoinError(
                    f"duplicate evidence row for question {key[0]} arm {key[1]} "
                    f"(line {lineno} of {path.name})"
                )
            index[key] = row
    return index


def verify_evidence_digest(evidence_path: Path, metadata: dict[str, Any]) -> bool:
    """QA 元数据声明了 ``evidence_sha256`` 时核对证据文件实际摘要, 不符即拒绝.

    旧文件没有该字段时返回 True(无法核对, 由调用方如实报告覆盖范围).
    """
    declared = metadata.get("evidence_sha256")
    if not declared:
        return True
    actual = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
    if actual != declared:
        raise EvidenceJoinError(
            f"evidence digest mismatch: metadata declares {declared}, "
            f"file {evidence_path.name} hashes to {actual}"
        )
    return True


def join_validate(
    qa_rows: list[dict[str, Any]],
    evidence: dict[tuple[str, str], dict[str, Any]],
    retrieval_rows: dict[str, dict[str, Any]],
    *,
    arm: str,
    retrieval_arm: str,
    embedding_fingerprint: str | None = None,
) -> dict[str, Any]:
    """校验 QA、证据、检索三份落盘是同一次运行的完整一致快照.

    ``embedding_fingerprint`` 是检索落盘声明的嵌入模型指纹; 证据行带
    ``embedding_fingerprint`` 字段时逐行比对, 不符即拒绝（§2.5: 跨嵌入模型
    的证据与检索不能合表）。任一缺题、排名不符或指纹不符都抛
    :class:`EvidenceJoinError`; 指纹任一侧缺失时计入未核对覆盖, 如实报告.
    """
    missing: list[str] = []
    ranked_checked = 0
    mismatched: list[str] = []
    fingerprint_checked = 0
    fingerprint_missing = 0
    for row in qa_rows:
        qid = str(row["question_id"])
        if row["arms"].get(arm) is None:
            continue
        line = evidence.get((qid, arm))
        if line is None:
            missing.append(qid)
            continue
        stamped = line.get("embedding_fingerprint")
        if embedding_fingerprint is not None:
            if stamped is None:
                fingerprint_missing += 1
            elif stamped == embedding_fingerprint:
                fingerprint_checked += 1
            else:
                raise EvidenceJoinError(
                    f"embedding fingerprint mismatch for question {qid}: evidence "
                    f"{stamped} vs retrieval {embedding_fingerprint}"
                )
        source = retrieval_rows.get(qid)
        ranked = line.get("ranked_sessions")
        if source is None or not isinstance(ranked, list):
            continue
        reference = (source.get("arms") or {}).get(retrieval_arm, {}).get("ranked")
        if reference is None:
            continue
        ranked_checked += 1
        if ranked != reference:
            mismatched.append(qid)
    if missing:
        raise EvidenceJoinError(
            f"evidence rows missing for {len(missing)} questions: {missing[:8]}"
        )
    if mismatched:
        raise EvidenceJoinError(
            f"top-k ranking differs from retrieval file for {len(mismatched)} "
            f"questions: {mismatched[:8]}"
        )
    extra = sorted(
        qid for (qid, row_arm) in evidence if row_arm == arm and qid not in {
            str(row["question_id"]) for row in qa_rows
        }
    )
    return {
        "n_qa_rows": len(qa_rows),
        "n_evidence_rows": len(evidence),
        "n_rankings_crosschecked": ranked_checked,
        "n_unmatched_evidence": len(extra),
        "n_fingerprints_checked": fingerprint_checked,
        "n_fingerprints_unstamped": fingerprint_missing,
    }
