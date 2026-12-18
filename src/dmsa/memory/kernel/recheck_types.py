"""库内复查的预算、目标、诊断与只读端口。"""

from __future__ import annotations

import hashlib
import math
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol

from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.kernel.recheck_text import MAX_LOOKUP_TERMS

Action = Literal["lookup", "stop"]
TargetKind = Literal["clause", "pointer", "reference"]

# 可观察信号: 只描述「首轮证据露出了什么疑点」, 不描述标准答案.
SIGNAL_CONFLICT = "same_range_conflict"
SIGNAL_REVISION = "known_revision_pointer"
SIGNAL_REFERENCE = "missing_reference"
SIGNAL_OBSOLETE = "obsolete_evidence"
SIGNAL_UNSUPPORTED = "unsupported_evidence"
SIGNAL_DISPUTED = "disputed_evidence"

# 停止原因: 每个 stop 都必须能独立复现, 便于统计未触发与无收益.
STOP_HEALTHY = "healthy_evidence"
STOP_NO_EVIDENCE = "no_evidence"
STOP_BUDGET = "budget_exhausted"
STOP_ALREADY = "already_rechecked"
STOP_NO_KEY = "no_lookup_key"
STOP_ORDERED = "conflict_ordered_by_revision"

# 一次复查最多两个目标, 保证单次批量查询有界.
MAX_TARGETS = 2


@dataclass(frozen=True)
class RecheckCandidate:
    """首轮候选与状态闸门提供的元数据。"""

    source_id: str
    text: str
    score: float = 0.0
    revision: int = 0
    clause: str = ""
    superseded: bool = False
    revoked: bool = False
    unsupported: bool = False
    disputed: bool = False

    def __post_init__(self) -> None:
        """拒绝空来源、空正文与非法版本号."""
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise CodingMemoryValidationError("source_id must be nonempty text")
        if not isinstance(self.text, str) or not self.text.strip():
            raise CodingMemoryValidationError("text must be nonempty text")
        if type(self.revision) is not int or self.revision < 0:
            raise CodingMemoryValidationError("revision must be a nonnegative integer")

    def to_dict(self) -> dict[str, object]:
        """隐藏用户正文和条款。"""
        return {k: v for k, v in vars(self).items() if k not in ("text", "clause")}


@dataclass
class _Allowance:
    """同一请求的不可变预算副本共享一次领取状态。"""

    taken: bool = False


_CLAIM = threading.Lock()


@dataclass(frozen=True)
class RecheckBudget:
    """一次 Search 内的复查额度; 首版最多一次批量读取."""

    max_lookups: int = 1
    max_candidates: int = 8
    max_sql: int = 1
    max_targets: int = MAX_TARGETS
    deadline: float | None = None  # time.monotonic() 绝对秒数
    _allowance: _Allowance = field(default_factory=_Allowance, compare=False, repr=False)

    def __post_init__(self) -> None:
        """所有开销维度均允许耗尽。"""
        bounds = {"max_lookups": 1, "max_candidates": 50, "max_sql": 1, "max_targets": MAX_TARGETS}
        for name, upper in bounds.items():
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= upper:
                raise CodingMemoryValidationError(f"{name} must be in [0, {upper}]")
        if self.deadline is not None and (
            type(self.deadline) not in (int, float) or not math.isfinite(self.deadline)
        ):
            raise CodingMemoryValidationError("deadline must be finite")

    @property
    def available(self) -> bool:
        """任一额度归零即停止。"""
        return not self._allowance.taken and all(
            (self.max_lookups, self.max_candidates, self.max_sql, self.max_targets)
        )

    def claim(self, plan: RecheckBudget) -> bool:
        """检查并占用计划与执行两端额度，锁只覆盖内存标记。"""
        with _CLAIM:
            if not self.available or not plan.available:
                return False
            self._allowance.taken = plan._allowance.taken = True
            return True

    def consume(self) -> RecheckBudget:
        """扣除唯一一次调用。"""
        return replace(self, max_lookups=0)

    def to_dict(self) -> dict[str, int]:
        """汇总额度。"""
        return {k: v for k, v in vars(self).items() if k.startswith("max_")}


@dataclass
class ReadMeter:
    """仅一次端口调用共享的计数器，异常时保留已发生的开销。"""

    deadline: float  # perf_counter 绝对秒数，仅在本次调用有效
    sql: int = 0
    returned: int = 0


@dataclass(frozen=True)
class RecheckKey:
    """调用方提供的可用修订/引用索引项; 只放行白名单内的键."""

    kind: TargetKind
    key: str
    terms: tuple[str, ...] = ()
    revision: int | None = None

    def __post_init__(self) -> None:
        """拒绝未知种类、空键与超长词表."""
        if self.kind not in ("clause", "pointer", "reference"):
            raise CodingMemoryValidationError("unknown recheck key kind")
        if not isinstance(self.key, str) or not self.key.strip():
            raise CodingMemoryValidationError("recheck key must be nonempty text")
        if len(self.terms) > MAX_LOOKUP_TERMS:
            raise CodingMemoryValidationError("too many lookup terms")


@dataclass(frozen=True)
class RecheckTarget:
    """一次补查的目标: 目标种类、检索键与收窄词."""

    kind: TargetKind
    key: str
    terms: tuple[str, ...] = ()
    subject: str = ""
    relation: str = ""
    source_ids: tuple[str, ...] = ()
    max_revision: int | None = None

    def __post_init__(self) -> None:
        """拒绝未知种类、空键与超长词表."""
        if self.kind not in ("clause", "pointer", "reference"):
            raise CodingMemoryValidationError("unknown recheck target kind")
        if not isinstance(self.key, str) or not self.key.strip():
            raise CodingMemoryValidationError("recheck target key must be nonempty text")
        if len(self.terms) > MAX_LOOKUP_TERMS:
            raise CodingMemoryValidationError("too many lookup terms")

    def to_dict(self) -> dict[str, object]:
        """返回可序列化的目标."""
        return {
            "kind": self.kind,
            "key_digest": hashlib.sha256(self.key.encode()).hexdigest()[:16],
            "source_ids": list(self.source_ids),
        }


@dataclass(frozen=True)
class RecheckDecision:
    """复查决策: 停止或一次查询计划; 两者都不改写候选本身."""

    action: Action
    reason: str
    query: str = ""
    signals: tuple[str, ...] = ()
    targets: tuple[RecheckTarget, ...] = ()
    limit: int = 0
    known_rev: int | None = None
    valid_at: str | None = None
    budget: RecheckBudget = field(default_factory=RecheckBudget)

    def __post_init__(self) -> None:
        """动作与目标必须自洽: lookup 至少一个目标, stop 不得带目标."""
        if type(self.limit) is not int or self.limit < 0:
            raise CodingMemoryValidationError("invalid lookup limit")
        if self.action not in ("lookup", "stop"):
            raise CodingMemoryValidationError("unknown recheck action")
        if self.action == "lookup" and not self.targets:
            raise CodingMemoryValidationError("lookup decision requires at least one target")
        if self.action == "stop" and self.targets:
            raise CodingMemoryValidationError("stop decision must not carry targets")

    @property
    def should_lookup(self) -> bool:
        """是否需要执行一次补查."""
        return self.action == "lookup"

    def to_dict(self) -> dict[str, object]:
        """决策摘要不包含查询和用户原文。"""
        keys = ("action", "reason", "limit", "known_rev", "valid_at")
        values = {key: getattr(self, key) for key in keys}
        return {
            **values,
            "signals": list(self.signals),
            "targets": [t.to_dict() for t in self.targets],
            "budget": self.budget.to_dict(),
        }


@dataclass(frozen=True)
class RecheckRow:
    """补查来源和原文半开区间。"""

    source_id: str
    text: str
    revision: int = 0
    kind: str = ""
    key: str = ""
    clause: str = ""
    valid_from: str = ""
    valid_until: str = ""
    superseded: bool = False
    revoked: bool = False
    message_id: str = ""
    start: int = 0
    end: int = 0

    def __post_init__(self) -> None:
        """拒绝空来源与非法版本号."""
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise CodingMemoryValidationError("recheck row source_id must be nonempty text")
        if type(self.revision) is not int or self.revision < 0:
            raise CodingMemoryValidationError("recheck row revision must be nonnegative")
        if type(self.start) is not int or self.start < 0:
            raise CodingMemoryValidationError("recheck row start must be nonnegative")
        if type(self.end) is not int or self.end < self.start:
            raise CodingMemoryValidationError("recheck row end must not precede start")

    def to_dict(self) -> dict[str, object]:
        """仅输出来源和版本，隐藏原文。"""
        return {k: v for k, v in vars(self).items() if k not in ("text", "key", "clause")}


@dataclass(frozen=True)
class LookupOutcome:
    """一次只读取证的结果与消耗; 失败也视作额度已使用."""

    attempted: bool
    rows: tuple[RecheckRow, ...]
    targets: tuple[RecheckTarget, ...] = ()
    elapsed_ms: float = 0.0
    error: str = ""
    reason: str = ""
    budget: RecheckBudget = field(default_factory=RecheckBudget)

    sql_count: int = 0
    returned_rows: int = 0

    @property
    def consumed(self) -> bool:
        """额度是否已被本次调用占用."""
        return self.attempted

    def to_dict(self) -> dict[str, object]:
        """返回可序列化的取证摘要."""
        return {
            **vars(self),
            "rows": len(self.rows),
            "target_count": len(self.targets),
            "elapsed_ms": round(self.elapsed_ms, 3),
            "budget": self.budget.to_dict(),
            "targets": [target.to_dict() for target in self.targets],
        }


class RecheckLookup(Protocol):
    """只读补查端口。"""

    def __call__(
        self,
        targets: Sequence[RecheckTarget],
        *,
        limit: int,
        known_rev: int | None,
        valid_at: str | None,
    ) -> Sequence[RecheckRow]:
        """按目标读取已授权来源。"""
