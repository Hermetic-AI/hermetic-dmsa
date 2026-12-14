"""问答评测的臂名、变体选择与阈值后缀解析.

独立成模块以避免 ``qa.py`` 与执行层之间的循环导入；``qa.py`` 重新导出这些
名字，外部调用方仍可从 ``benchmarks.vertical.qa`` 导入。
"""

from __future__ import annotations

QA_ARMS = (
    "no_memory",
    "sparse_evidence",
    "sparse_evidence_sequence",
    "sparse_evidence_dated",
    "sparse_evidence_dated_sequence",
    "sparse_evidence_dated_sorted",
    "sparse_evidence_gated",
    "sparse_evidence_gated_hits",
    "hybrid_evidence",
    "hybrid_evidence_gated",
    "recency_evidence",
)
VARIANT_BY_ARM = {
    "sparse_evidence_sequence": "sequence",
    "sparse_evidence_dated": "dated",
    "sparse_evidence_dated_sequence": "dated_sequence",
    "sparse_evidence_dated_sorted": "dated",
    "sparse_evidence_gated": "dated",
    "sparse_evidence_gated_hits": "dated",
}
DATED_ARMS = tuple(
    arm for arm, variant in VARIANT_BY_ARM.items() if variant.startswith("dated")
)
SEQUENCE_ARMS = tuple(
    arm for arm, variant in VARIANT_BY_ARM.items() if "sequence" in variant
)
PLAIN_ARMS = (
    "no_memory",
    "sparse_evidence",
    "hybrid_evidence",
    "hybrid_evidence_gated",
    "recency_evidence",
)
PREFERENCE_TYPE = "single-session-preference"


def parse_arm(arm: str) -> tuple[str, float | None]:
    """拆出臂名与门阈值后缀（例如 ``sparse_evidence_gated@0.7``）.

    允许在同一轮里并排比较不同门阈值：证据与模型完全相同，只有阈值不同。
    """
    if "@" not in arm:
        return arm, None
    base, _, raw = arm.partition("@")
    try:
        return base, float(raw)
    except ValueError as exc:
        raise ValueError(f"invalid gate threshold in arm: {arm}") from exc


def variant_for_arm(arm: str) -> str:
    """返回臂对应的写入变体；非 dated/sequence 臂统一用 plain."""
    return VARIANT_BY_ARM.get(arm, "plain")


def variants_for(arms: tuple[str, ...]) -> list[str]:
    """按臂决定需要写入哪几种记忆变体（去重、排序）."""
    return sorted({variant_for_arm(arm) for arm in arms})
