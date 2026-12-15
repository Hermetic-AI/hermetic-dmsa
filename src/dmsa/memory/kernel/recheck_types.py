"""库内证据复查的数据结构: 候选、预算、目标、决策、来源行与只读端口.

只有不可变数据与参数校验, 不含触发规则与数据库访问; 规则在
:mod:`dmsa.memory.kernel.recheck`, 合并与记账在
:mod:`dmsa.memory.kernel.recheck_merge`.
"""

from __future__ import annotations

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
    """首轮候选的复查视图; 由 05 装配, 本模块只读不改.

    ``clause`` 是可选的显式条款键(``subject|relation``); 失效与状态标志来自
    05 的 ``support_state``: ``superseded``(被取代)、``revoked``(已撤销)、
    ``unsupported``(待补, support_lost)、``disputed``(争议)。它们只影响触发
    判断, 不改变候选正文。
    """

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
        if isinstance(self.revision, bool) or type(self.revision) is not int or self.revision < 0:
            raise CodingMemoryValidationError("revision must be a nonnegative integer")

    def to_dict(self) -> dict[str, object]:
        """返回可序列化的候选摘要."""
        return {
            "source_id": self.source_id,
            "revision": self.revision,
            "clause": self.clause,
            "superseded": self.superseded,
            "revoked": self.revoked,
            "unsupported": self.unsupported,
            "disputed": self.disputed,
        }


@dataclass(frozen=True)
class RecheckBudget:
    """一次 Search 内的复查额度; 首版最多一次批量读取."""

    max_lookups: int = 1
    max_candidates: int = 8

    def __post_init__(self) -> None:
        """把额度限制在 0..1 与 1..50, 防止递归或扩大候选."""
        if type(self.max_lookups) is not int or not 0 <= self.max_lookups <= 1:
            raise CodingMemoryValidationError("max_lookups must be 0 or 1")
        if type(self.max_candidates) is not int or not 1 <= self.max_candidates <= 50:
            raise CodingMemoryValidationError("max_candidates must be in [1, 50]")

    def consume(self) -> RecheckBudget:
        """原子扣减一次额度; 调用方持有返回值后无法再借出第二次."""
        return replace(self, max_lookups=self.max_lookups - 1)

    def to_dict(self) -> dict[str, int]:
        """返回可序列化的剩余额度."""
        return {"max_lookups": self.max_lookups, "max_candidates": self.max_candidates}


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
            "key": self.key,
            "terms": list(self.terms),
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
        """返回可序列化的决策与剩余预算."""
        return {
            "action": self.action,
            "reason": self.reason,
            "query": self.query,
            "signals": list(self.signals),
            "targets": [target.to_dict() for target in self.targets],
            "limit": self.limit,
            "known_rev": self.known_rev,
            "valid_at": self.valid_at,
            "budget": self.budget.to_dict(),
        }


@dataclass(frozen=True)
class RecheckRow:
    """补查读到的一条来源; 只读快照, 不参与写回或事实合成.

    ``source_id`` 是切片 ID, ``message_id`` 与 ``start/end`` 用于按「消息 ID +
    版本 + 原文区间」追溯; 事实表没有字符偏移时两个端点保持 0。
    """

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
        if isinstance(self.revision, bool) or type(self.revision) is not int or self.revision < 0:
            raise CodingMemoryValidationError("recheck row revision must be nonnegative")
        if isinstance(self.start, bool) or type(self.start) is not int or self.start < 0:
            raise CodingMemoryValidationError("recheck row start must be nonnegative")
        if isinstance(self.end, bool) or type(self.end) is not int or self.end < self.start:
            raise CodingMemoryValidationError("recheck row end must not precede start")

    def to_dict(self) -> dict[str, object]:
        """返回可序列化的来源行."""
        return {
            "source_id": self.source_id,
            "message_id": self.message_id,
            "revision": self.revision,
            "kind": self.kind,
            "key": self.key,
            "start": self.start,
            "end": self.end,
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
            "superseded": self.superseded,
            "revoked": self.revoked,
        }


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

    @property
    def consumed(self) -> bool:
        """额度是否已被本次调用占用."""
        return self.attempted

    def to_dict(self) -> dict[str, object]:
        """返回可序列化的取证摘要."""
        return {
            "attempted": self.attempted,
            "reason": self.reason,
            "error": self.error,
            "rows": len(self.rows),
            "elapsed_ms": round(self.elapsed_ms, 3),
            "budget": self.budget.to_dict(),
            "targets": [target.to_dict() for target in self.targets],
        }


class RecheckLookup(Protocol):
    """只读补查端口: 实现方负责 scope/版本/时间过滤, 本模块不触库."""

    def __call__(
        self,
        targets: Sequence[RecheckTarget],
        *,
        limit: int,
        known_rev: int | None,
        valid_at: str | None,
    ) -> Sequence[RecheckRow]:
        """按目标读取同 scope 的来源; 不得跨用户取回后再过滤."""
        ...
