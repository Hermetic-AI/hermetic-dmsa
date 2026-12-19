"""一次检索的授权快照、补查额度与最终装包凭据。"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.derived_support import unsupported_derived
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.coding.trust import STATE_DISPUTED, STATE_EVICTED
from dmsa.memory.coding.trust_store import states_map
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.recheck_types import RecheckBudget
from dmsa.memory.kernel.span_types import SpanChoices
from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_progress_store import ACTION_WITHDRAW, decisions_at
from dmsa.memory.kernel.support_recheck import CandidateSet, DeliveryLimits
from dmsa.memory.kernel.support_sets import Delivery
from dmsa.memory.kernel.support_state import SupportContext


def authorized(
    store: CodingStore, scope: str, as_of: AsOf | None, rev: int, candidates: Iterable[str]
) -> frozenset[str]:
    """只枚举本分区可见的 ID。信任撤销即使不推进写版本也要复核。"""
    clause, values = as_of_filter("c", as_of)
    ids = list(set(candidates))
    allowed: set[str] = set()
    for i in range(0, len(ids), 400):
        window = ids[i : i + 400]
        slots = ",".join("?" for _ in window)
        batch = [
            str(r[0])
            for r in store.db.execute(
                f"SELECT c.id FROM chunks c WHERE c.user_id=? AND c.id IN ({slots})" + clause,
                (scope, *window, *values),
            )
        ]
        if not batch:
            continue
        states = states_map(store.db, scope, batch)
        unavailable = unsupported_derived(store.db, scope, batch)
        nodes = {cid: Node.chunk(scope, cid).id for cid in batch}
        actions = decisions_at(store.db, list(nodes.values()), rev)
        allowed.update(
            cid
            for cid in batch
            if cid not in unavailable
            and states[cid] not in (STATE_DISPUTED, STATE_EVICTED)
            and actions.get(nodes[cid]) != ACTION_WITHDRAW
        )
    return frozenset(allowed)


@dataclass
class ReadFrame:
    """每次 Search 独享。授权只能收紧，重查用掉的预算不能再分配。"""

    scope: str
    epoch: int
    day: str
    known: int
    as_of: AsOf | None
    policy: SearchPolicy
    query: str
    top_k: int
    store: CodingStore
    budget: RecheckBudget
    receipts: list[Delivery] = field(default_factory=list)
    allowed_ids: frozenset[str] | None = None
    checked: set[str] = field(default_factory=set)
    excluded: set[str] = field(default_factory=set)
    choices: dict[str, SpanChoices] = field(default_factory=dict)
    focus: dict[str, str] | None = None

    notices: frozenset[str] = frozenset()
    explicit_day: bool = False

    def remember_revocations(self, dropped: frozenset[str]) -> None:
        """仅跟踪本次召回中与查询有关的已撤销条款，不把被撤销的正文交给装包。"""
        from dmsa.memory.kernel.evidence_scope import relevant_revocations

        self.verify(dropped)
        visible = tuple(cid for cid in dropped if cid in self)
        if visible:
            rows = self.store.rows_by_ids(self.scope, visible, self.as_of)
            self.notices = relevant_revocations(
                self.store.db,
                self.scope,
                self.day,
                self.known,
                self.query,
                [str(row["text"]) for row in rows if row["role"] == "user"],
            )

    def verify(self, ids: Iterable[str]) -> None:
        """只核验实际候选；扩展时继续独立核验新增 ID。"""
        pending = set(ids) - self.checked - self.excluded
        if self.allowed_ids is not None:
            pending.intersection_update(self.allowed_ids)
        if pending:
            good = authorized(self.store, self.scope, self.as_of, self.known, pending)
            self.checked.update(good)
            self.excluded.update(pending - good)

    def __contains__(self, cid: str) -> bool:
        """扩展时只读取权限内的来源。"""
        if cid not in self.checked and cid not in self.excluded:
            self.verify((cid,))
        return (
            cid in self.checked
            and cid not in self.excluded
            and (self.allowed_ids is None or cid in self.allowed_ids)
        )

    @classmethod
    def begin(
        cls,
        store: CodingStore,
        scope: str,
        query: str,
        policy: SearchPolicy,
        top_k: int,
        as_of: AsOf | None,
        valid_at: str | None,
    ) -> ReadFrame:
        """只给一次库内补查分配截止时间，超时退回合规首轮。"""
        budget = RecheckBudget(deadline=time.monotonic() + 1.0)
        epoch = store.revision(scope)
        known = as_of.revision if as_of and as_of.revision is not None else epoch
        day = SupportContext(scope, valid_at, known).day
        return cls(
            scope,
            epoch,
            day,
            known,
            as_of,
            policy,
            query,
            top_k,
            store,
            budget,
            explicit_day=valid_at is not None,
        )

    def options(self, store: CodingStore) -> dict[str, Any]:
        """向装包层传递不可扩大的授权及同请求回执容器。"""
        from dmsa.memory.coding.source_choices import SourceChoices

        return {
            "allowed_ids": self,
            "receipts": self.receipts,
            "focus": self.focus,
            "notices": self.notices,
            "choices": SourceChoices(store, self).resolve if self.policy.source_span else None,
        }

    def narrow(self, candidates: CandidateSet) -> None:
        """02 已判失效的来源不能由稠密、邻居或依赖扩展重新带回。"""
        limits = candidates.extra_hits
        if isinstance(limits, DeliveryLimits):
            self.excluded.update(limits.excluded)
            if limits.allowed_ids is not None:
                self.allowed_ids = (
                    limits.allowed_ids
                    if self.allowed_ids is None
                    else self.allowed_ids & limits.allowed_ids
                )
        if candidates.report:
            self.budget = candidates.report.outcome.budget

    def finish(self, store: CodingStore, hits: list[SearchHit]) -> list[SearchHit]:
        """复核组、整段费用与当前授权，任何失配都不能补回被过滤的来源。"""
        policy = self.policy
        hits = [h for h in hits if h.id in self]
        if self.receipts:
            hits = list(
                self.receipts[-1].revalidate(
                    hits, top_k=self.top_k, max_chars=policy.max_chars, max_tokens=policy.max_tokens
                )
            )
        elif policy.evidence_sets:
            return []
        if self.focus is not None and (
            len(hits) != len(self.focus)
            or {h.id for h in hits} != self.focus.keys()
            or any(not h.content.endswith(self.focus[h.id]) for h in hits)
        ):
            return []
        text = SEPARATOR.join(h.content for h in hits)
        if (
            len(hits) > self.top_k
            or len(text) > policy.max_chars
            or estimate_tokens(text) > policy.max_tokens
        ):
            return []
        if not hits or store.revision(self.scope) != self.epoch:
            return []
        if self.checked != authorized(store, self.scope, self.as_of, self.known, self.checked):
            return []
        return hits if store.revision(self.scope) == self.epoch else []
