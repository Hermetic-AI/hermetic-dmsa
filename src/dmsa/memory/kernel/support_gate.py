"""读取闸门: 把统一的有效性判定接到检索候选上 (通用检索、历史分支与事实视图共用).

对一条切片, 闸门看它**承载的断言行** (见 :mod:`support_claims`) 而不是整段文字:

- 逐行核对后, 每一行都已不是现状 → 整条不作现状交付 (让位给后面的候选);
- 只有一部分行过期 → 不删掉其余行: 收窄为剩余现行行的子区间, 或就地留一句说明
  (见 :mod:`support_deliver`); 争议行照常交付, 说明加在来源头一侧;
- 合并 / 迁移产生的派生条目按来源判定: 来源全部不可用即不作现状交付。

条件化更新开关 (``SearchPolicy.scope_revision``) 打开时, 核对里再叠上方向 01 的可见性。
只开它而不开证据状态开关的路径、以及检索路径上的开关分派在
:mod:`support_policy_gate`。
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from dmsa.memory.coding.consolidation_store import DERIVED_ROLES
from dmsa.memory.coding.models import SearchHit
from dmsa.memory.kernel.support_claims import claims_in, layout_of
from dmsa.memory.kernel.support_deliver import STALE, trimmed
from dmsa.memory.kernel.support_eval import SupportState
from dmsa.memory.kernel.support_nodes import Node, slots
from dmsa.memory.kernel.support_state import (
    SupportContext,
    SupportVerdict,
    resolve_support,
)
from dmsa.observability import observe_count

DISPUTED = "disputed"
EXCEPTION = "exception"
SEGMENT = re.compile(r"^\[source=([^\]]+)\] (.*)$")
# 没有判定的行按现状处理 (闸门只对核对过的断言行下结论)。
_UNCHECKED = SupportVerdict("", SupportState.SUPPORTED, False, "")


@dataclass(frozen=True)
class GateResult:
    """一次闸门核对的结果.

    ``dropped`` 是不作现状交付的切片; ``rewrites`` 是需要收窄或改写的切片
    (相对原正文的 起始, 结束, 新正文); ``notes`` 是加在来源头一侧的方括号说明;
    ``checked`` 是核对过的断言行数。
    """

    dropped: frozenset[str] = frozenset()
    rewrites: Mapping[str, tuple[int, int, str]] = field(default_factory=dict)
    notes: Mapping[str, str] = field(default_factory=dict)
    checked: int = 0

    def __or__(self, other: GateResult) -> GateResult:
        """合并两次核对 (候选阶段与扩展阶段各核对一次时使用)."""
        return GateResult(
            self.dropped | other.dropped,
            {**self.rewrites, **other.rewrites},
            {**self.notes, **other.notes},
            self.checked + other.checked,
        )


def _all_stale(lines: Sequence[str], verdicts: Mapping[str, SupportVerdict]) -> bool:
    """切片里每一个非空行都是已不是现状的断言."""
    return bool(lines) and all(verdicts.get(line, _UNCHECKED).state in STALE for line in lines)


def _texts(db: sqlite3.Connection, scope: str, ids: Iterable[str]) -> dict[str, str]:
    """读取切片正文."""
    wanted = sorted(ids)
    return {
        str(row["id"]): str(row["text"])
        for row in db.execute(
            f"SELECT id,text FROM chunks WHERE user_id=? AND id IN ({slots(wanted)})",
            (scope, *wanted),
        ).fetchall()
    }


def segments(hits: Sequence[SearchHit]) -> list[tuple[SearchHit, list[tuple[str, str, int]]]]:
    """拆出每条事实视图返回里的 ``[source=消息] 正文`` 段及其所在行号."""
    parsed: list[tuple[SearchHit, list[tuple[str, str, int]]]] = []
    for hit in hits:
        found = []
        for index, line in enumerate(hit.content.split("\n")):
            match = SEGMENT.match(line)
            if match:
                found.append((match[1], match[2], index))
        parsed.append((hit, found))
    return parsed


def line_delivery(
    db: sqlite3.Connection,
    scope: str,
    claims: Mapping[str, Sequence[str]],
    nodes: Mapping[tuple[str, str], str],
    verdicts: Mapping[str, SupportVerdict],
) -> tuple[set[str], dict[str, tuple[int, int, str]], dict[str, str]]:
    """按逐行判定决定每条切片是整条不交付、收窄, 还是加争议 / 例外说明.

    ``verdicts`` 按节点 ID 给出; 没有判定的行按现状处理, 所以只核对了一部分行的切片,
    其余行照常交付。
    """
    dropped: set[str] = set()
    rewrites: dict[str, tuple[int, int, str]] = {}
    notes: dict[str, str] = {}
    texts = _texts(db, scope, claims)
    for item, bodies in claims.items():
        line_verdicts = {body: verdicts.get(nodes[item, body], _UNCHECKED) for body in bodies}
        lines = [line.strip() for line in texts[item].splitlines() if line.strip()]
        if _all_stale(lines, line_verdicts):
            dropped.add(item)
            continue
        change = trimmed(texts[item], line_verdicts)
        if change is not None:
            rewrites[item] = change
        tags = [
            f"[{tag}]"
            for tag, on in (
                (DISPUTED, any(v.state == SupportState.DISPUTED for v in line_verdicts.values())),
                (EXCEPTION, any(v.reason == "restricted" for v in line_verdicts.values())),
            )
            if on
        ]
        if tags:
            notes[item] = " ".join(tags) + "\n"
    return dropped, rewrites, notes


def gate_chunks(
    db: sqlite3.Connection,
    scope: str,
    chunk_ids: Iterable[str],
    *,
    valid_at: str | None = None,
    known_rev: int | None = None,
    claims: bool = False,
    query: str = "",
) -> GateResult:
    """核对一批切片: 返回不作现状交付的切片、需要改写的切片与来源头一侧的说明."""
    ids = tuple(dict.fromkeys(chunk_ids))
    if not ids:
        return GateResult()
    layout = layout_of(db, scope, ids)
    if not layout:
        return GateResult()
    context = SupportContext(scope, valid_at, known_rev, claims, query)
    derived = {
        Node.chunk(scope, item).id: item
        for item, place in layout.items()
        if place.role in DERIVED_ROLES
    }
    verdicts = resolve_support(db, context, derived) if derived else {}
    dropped = {derived[node] for node, verdict in verdicts.items() if not verdict.current}
    plain = [item for item in ids if item in layout and item not in dropped]
    found, nodes = claims_in(db, scope, layout, plain, claims=claims)
    if not found:
        result = GateResult(frozenset(dropped))
        observe_count("dmsa.support.gate_dropped", len(result.dropped))
        return result
    verdicts = resolve_support(db, context, nodes.values())
    removed, rewrites, notes = line_delivery(db, scope, found, nodes, verdicts)
    result = GateResult(
        frozenset(dropped | removed), rewrites, notes, sum(map(len, found.values()))
    )
    observe_count("dmsa.support.gate_checked", result.checked)
    observe_count("dmsa.support.gate_dropped", len(result.dropped))
    return result


def gate_fact_hits(
    db: sqlite3.Connection,
    scope: str,
    hits: Sequence[SearchHit],
    *,
    valid_at: str | None = None,
    known_rev: int | None = None,
    claims: bool = False,
    query: str = "",
) -> tuple[list[SearchHit], int]:
    """事实视图的后置核对: 每条返回里的每个事实行都要是现状, 争议行加标注.

    返回 (保留的命中, 剔除条数)。两跳与别名的返回由多段 ``[source=...] 正文``
    组成, 任何一段不是现状都整条剔除 —— 结论不能只靠其中一半成立。
    """
    parsed = segments(hits)
    nodes = {
        (mid, body): Node.fact(scope, mid, body).id
        for _, parts in parsed
        for mid, body, _ in parts
    }
    context = SupportContext(scope, valid_at, known_rev, claims, query)
    verdicts = resolve_support(db, context, nodes.values())
    kept: list[SearchHit] = []
    dropped = 0
    for hit, parts in parsed:
        states = [(mid, body, index, verdicts[nodes[mid, body]]) for mid, body, index in parts]
        if any(not verdict.current for _, _, _, verdict in states):
            dropped += 1
            continue
        lines = hit.content.split("\n")
        for mid, body, index, verdict in states:
            if verdict.state == SupportState.DISPUTED:
                lines[index] = f"[source={mid}] [{DISPUTED}] {body}"
        kept.append(SearchHit(hit.id, "\n".join(lines), hit.score))
    observe_count("dmsa.support.gate_checked", len(nodes))
    observe_count("dmsa.support.gate_dropped", dropped)
    return kept, dropped


__all__ = [
    "DISPUTED",
    "EXCEPTION",
    "GateResult",
    "gate_chunks",
    "gate_fact_hits",
    "line_delivery",
    "segments",
]
