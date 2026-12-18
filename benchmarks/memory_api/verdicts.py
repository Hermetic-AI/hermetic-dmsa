"""评分结果的数据结构。

判定记录要能落盘、读回并参与指标统计, 因此提供稳定的 ``to_dict`` /
``from_dict``。判定口径:

* ``pass`` —— 必需依据齐备且无旧值混入;
* ``fail`` —— 缺依据、旧值当现状、跨作用域污染、越权返回或空返回;
* ``pending`` —— 措辞含糊, 无法判定是现状还是历史（不算通过）;
* ``empty_allowed`` —— 允许空档且确实没有返回;
* ``error`` —— 接口失败。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

VERDICT_PASS = "pass"
VERDICT_FAIL = "fail"
VERDICT_PENDING = "pending"
VERDICT_EMPTY_ALLOWED = "empty_allowed"
VERDICT_ERROR = "error"


@dataclass(frozen=True)
class ProbeVerdict:
    """单个检索点的判定结果。"""

    case_id: str
    side: str
    probe_id: str
    verdict: str
    reasons: tuple[str, ...] = ()
    current_values: tuple[str, ...] = ()
    stale_leaks: tuple[str, ...] = ()
    scope_violations: tuple[str, ...] = ()
    foreign_leaks: tuple[str, ...] = ()
    missing_groups: tuple[str, ...] = ()
    optional_satisfied: tuple[str, ...] = ()
    optional_total: int = 0
    limit_missing: tuple[str, ...] = ()
    limit_total: int = 0
    pending: tuple[str, ...] = ()
    first_hit_valid: bool = False
    hit_count: int = 0
    required_total: int = 0
    allow_empty: bool = False
    view: str = "current"
    text: str = ""

    @property
    def passed(self) -> bool:
        """是否算作该检索点通过。"""
        return self.verdict in (VERDICT_PASS, VERDICT_EMPTY_ALLOWED)

    def to_dict(self) -> dict[str, Any]:
        """导出为可写入 JSONL 的记录。"""
        return {
            "case_id": self.case_id,
            "side": self.side,
            "probe_id": self.probe_id,
            "verdict": self.verdict,
            "reasons": list(self.reasons),
            "current_values": list(self.current_values),
            "stale_leaks": list(self.stale_leaks),
            "scope_violations": list(self.scope_violations),
            "foreign_leaks": list(self.foreign_leaks),
            "missing_groups": list(self.missing_groups),
            "optional_satisfied": list(self.optional_satisfied),
            "optional_total": self.optional_total,
            "limit_missing": list(self.limit_missing),
            "limit_total": self.limit_total,
            "pending": list(self.pending),
            "first_hit_valid": self.first_hit_valid,
            "hit_count": self.hit_count,
            "required_total": self.required_total,
            "allow_empty": self.allow_empty,
            "view": self.view,
            "text": self.text,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProbeVerdict:
        """从落盘记录还原判定。"""
        return cls(
            case_id=str(raw["case_id"]),
            side=str(raw["side"]),
            probe_id=str(raw["probe_id"]),
            verdict=str(raw["verdict"]),
            reasons=tuple(raw.get("reasons", [])),
            current_values=tuple(raw.get("current_values", [])),
            stale_leaks=tuple(raw.get("stale_leaks", [])),
            scope_violations=tuple(raw.get("scope_violations", [])),
            foreign_leaks=tuple(raw.get("foreign_leaks", [])),
            missing_groups=tuple(raw.get("missing_groups", [])),
            optional_satisfied=tuple(raw.get("optional_satisfied", [])),
            optional_total=int(raw.get("optional_total", 0)),
            limit_missing=tuple(raw.get("limit_missing", [])),
            limit_total=int(raw.get("limit_total", 0)),
            pending=tuple(raw.get("pending", [])),
            first_hit_valid=bool(raw.get("first_hit_valid", False)),
            hit_count=int(raw.get("hit_count", 0)),
            required_total=int(raw.get("required_total", 0)),
            allow_empty=bool(raw.get("allow_empty", False)),
            view=str(raw.get("view", "current")),
            text=str(raw.get("text", "")),
        )


@dataclass(frozen=True)
class CaseVerdict:
    """一道题的整体判定: 两侧逐点判定 + 关系判定."""

    case_id: str
    relation: str
    passed: bool
    reasons: tuple[str, ...]
    probes: tuple[ProbeVerdict, ...] = field(default_factory=tuple)
    integrity: str = ""
    evidence_digest: str = ""
    plan_digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        """导出为可写入 JSONL 的记录。"""
        return {
            "case_id": self.case_id,
            "relation": self.relation,
            "integrity": self.integrity,
            "plan_digest": self.plan_digest,
            "evidence_digest": self.evidence_digest,
            "passed": self.passed,
            "reasons": list(self.reasons),
            "probes": [probe.to_dict() for probe in self.probes],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CaseVerdict:
        """从落盘记录还原判定。"""
        return cls(
            case_id=str(raw["case_id"]),
            integrity=str(raw.get("integrity", "")),
            evidence_digest=str(raw.get("evidence_digest", "")),
            plan_digest=str(raw.get("plan_digest", "")),
            relation=str(raw["relation"]),
            passed=bool(raw["passed"]),
            reasons=tuple(raw.get("reasons", [])),
            probes=tuple(ProbeVerdict.from_dict(probe) for probe in raw.get("probes", [])),
        )


__all__ = [
    "VERDICT_EMPTY_ALLOWED",
    "VERDICT_ERROR",
    "VERDICT_FAIL",
    "VERDICT_PASS",
    "VERDICT_PENDING",
    "CaseVerdict",
    "ProbeVerdict",
]
