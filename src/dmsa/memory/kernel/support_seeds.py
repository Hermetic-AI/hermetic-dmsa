"""变更检测: 从各本账里找出自身判定可能变了的节点, 增量同步据此只重算受影响的部分.

节点在「当前坐标」下的自身判定只依赖下面这些输入, 每一种都有账可查:

- 显式决定: ``support_decisions.revision``;
- 事实: ``temporal_facts.revision`` (新增断言会改变同键的现行判定) 与
  ``fact_status_events.decided_revision``;
- 原文行: 新的状态行 (取消 / 恢复) 让同一主体的条款行与更早的状态行重判, 新的属性陈述
  让同一 (主体, 属性) 的陈述行重判;
- 切片信任: ``memory_stats.updated_at`` 是水位, 统计有更新的切片与它承载的原文行重判;
- 依赖结构: ``support_edits`` 记着新增、改撤销版本或删除的组 (触发器维护)。

只随有效日变化的输入 (事实与条款的有效期、自述有效期) 不在这里: 跨天由调用方整体
重算。账本不足以判断时 (整组被删, 不知道少了哪些节点) 返回「整体重算」。所有查询都
按版本范围或水位走索引, 成本只与上次同步以来的变更量有关。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field

from dmsa.memory.coding.trust import STATE_DISPUTED, STATE_EVICTED, STATE_NEUTRAL
from dmsa.memory.coding.trust_store import states_map
from dmsa.memory.kernel.support_lines import carriers
from dmsa.memory.kernel.support_nodes import KIND_LINE, SEP, Node, loads_list, slots
from dmsa.memory.kernel.support_progress_store import pending_edits
from dmsa.memory.kernel.support_reverse import referenced
from dmsa.memory.kernel.support_rules import line_offsets

BATCH = 500


@dataclass
class Plan:
    """一次增量同步要做的事; ``rebuild`` 为真表示账本不够, 调用方应整体重算."""

    seeds: set[str] = field(default_factory=set)  # 自身判定可能变了的图内节点
    fresh: set[str] = field(default_factory=set)  # 新进入图、还没有索引行的节点
    conclusions: set[str] = field(default_factory=set)  # 依赖组变了的结论, 要重新推导
    gone: set[str] = field(default_factory=set)  # 已不在任何可见组里的节点, 索引行要删
    trusted: set[str] = field(default_factory=set)  # 统计有更新的图内切片, 判定未必变了
    edited: list[str] = field(default_factory=list)  # 结构变过的组号, 来源根反查表要刷新
    rebuild: bool = False

    @property
    def empty(self) -> bool:
        """没有任何变更."""
        return not (self.seeds or self.fresh or self.conclusions or self.gone or self.trusted)


def indexed(db: sqlite3.Connection, scope: str, nodes: Iterable[str]) -> set[str]:
    """这些节点里已经在图里的 (有索引行的); 按主键批量查, 不读整张表."""
    found: set[str] = set()
    items = sorted(set(nodes))
    for index in range(0, len(items), BATCH):
        window = items[index : index + BATCH]
        found.update(
            str(row[0])
            for row in db.execute(
                "SELECT node FROM support_current WHERE user_id=? "
                f"AND node IN ({slots(window)})",
                (scope, *window),
            )
        )
    return found


def _facts(db: sqlite3.Connection, scope: str, since: int, rev: int) -> set[str]:
    """状态变了或新写入的事实, 以及与它们同键的全部断言 (谁是现行可能因此改变)."""
    keys: set[tuple[str, str]] = set()
    nodes: set[str] = set()
    for row in db.execute(
        "SELECT mid,body,subject,relation FROM temporal_facts "
        "WHERE user_id=? AND revision>? AND revision<=?",
        (scope, since, rev),
    ).fetchall():
        keys.add((str(row[2]), str(row[3])))
        nodes.add(Node.fact(scope, str(row[0]), str(row[1])).id)
    for row in db.execute(
        "SELECT mid,body FROM fact_status_events WHERE user_id=? AND decided_revision>? "
        "AND decided_revision<=?",
        (scope, since, rev),
    ).fetchall():
        key = db.execute(
            "SELECT subject,relation FROM temporal_facts WHERE user_id=? AND mid=? AND body=?",
            (scope, str(row[0]), str(row[1])),
        ).fetchone()
        if key:
            keys.add((str(key[0]), str(key[1])))
    for subject, relation in sorted(keys):
        nodes.update(
            Node.fact(scope, str(row[0]), str(row[1])).id
            for row in db.execute(
                "SELECT mid,body FROM temporal_facts WHERE user_id=? AND subject=? "
                "AND relation=? AND revision<=?",
                (scope, subject, relation, rev),
            ).fetchall()
        )
    return nodes


def _lines(db: sqlite3.Connection, scope: str, since: int, rev: int) -> set[str]:
    """新的状态行与属性陈述, 以及与它们同主体 (同属性) 的其他行."""
    nodes: set[str] = set()
    for node, subject in db.execute(
        "SELECT node,subject FROM support_status WHERE user_id=? AND revision>? AND revision<=?",
        (scope, since, rev),
    ).fetchall():
        nodes.add(str(node))
        for table in ("support_status", "support_provisions"):
            nodes.update(
                str(row[0])
                for row in db.execute(
                    f"SELECT node FROM {table} WHERE user_id=? AND subject=?",
                    (scope, str(subject)),
                ).fetchall()
            )
    for node, subject, relation in db.execute(
        "SELECT node,subject,relation FROM support_properties "
        "WHERE user_id=? AND revision>? AND revision<=?",
        (scope, since, rev),
    ).fetchall():
        nodes.add(str(node))
        nodes.update(
            str(row[0])
            for row in db.execute(
                "SELECT node FROM support_properties WHERE user_id=? AND subject=? "
                "AND relation=?",
                (scope, str(subject), str(relation)),
            ).fetchall()
        )
    return nodes


def _trusted(db: sqlite3.Connection, scope: str, trust_at: int, plan: Plan) -> None:
    """切片统计自上次同步后有更新的: 信任状态与索引里记的不一致时, 它承载的节点才是候选.

    统计每次检索都会更新 (``retrieved`` 加一), 水位只圈得出「动过」的切片; 其中信任
    状态没变的 (动的是计数) 不需要重算任何节点。原文行的判定看承载它的切片, 所以只取
    落在那个切片区间里的行, 不是整条消息的行。
    """
    if not trust_at:
        return  # 还没有水位: 第一次同步本来就是整体重算。
    changed = db.execute(
        "SELECT s.chunk_id,c.message_id FROM memory_stats s "
        "JOIN chunks c ON c.user_id=s.user_id AND c.id=s.chunk_id "
        "WHERE s.user_id=? AND s.updated_at>=?",
        (scope, trust_at),
    ).fetchall()
    if not changed:
        return
    chunks = sorted({str(row[0]) for row in changed})
    current = states_map(db, scope, chunks)
    windows = carriers(db, scope, sorted({str(row[1]) for row in changed}))
    spans: dict[str, list[tuple[int, int, str]]] = {}
    for row in changed:
        chunk, mid = str(row[0]), str(row[1])
        if mid not in spans:
            message = db.execute(
                "SELECT content FROM messages WHERE user_id=? AND id=?", (scope, mid)
            ).fetchone()
            spans[mid] = line_offsets(str(message[0])) if message else []
        window = next(
            ((start, end) for cid, start, end in windows.get(mid, ()) if cid == chunk), None
        )
        if window is None:
            continue
        nodes = {
            Node.line(scope, mid, text).id
            for start, end, text in spans[mid]
            if window[0] <= start and end <= window[1]
        }
        nodes.add(Node.chunk(scope, chunk).id)
        nodes = indexed(db, scope, nodes)
        if nodes and _recorded(db, scope, nodes) != _kind(current.get(chunk, STATE_NEUTRAL)):
            plan.trusted |= nodes


def _kind(state: str) -> str:
    """信任状态里会写进自身判定的两种; 其余 (中性、可信) 对判定没有影响."""
    return state if state in (STATE_EVICTED, STATE_DISPUTED) else "other"


def _recorded(db: sqlite3.Connection, scope: str, nodes: set[str]) -> str:
    """索引里记下的信任状态 (按这些节点自身判定的原因码反推)."""
    reasons = {
        str(row[0]).rsplit(":", 1)[-1]
        for row in db.execute(
            "SELECT intrinsic FROM support_current WHERE user_id=? "
            f"AND node IN ({slots(sorted(nodes))})",
            (scope, *sorted(nodes)),
        ).fetchall()
    }
    if "evicted" in reasons:
        return STATE_EVICTED
    return STATE_DISPUTED if "contradicted" in reasons else "other"


def like_escape(text: str) -> str:
    """转义 LIKE 的通配符; 作用域标识里的下划线不该当成「任意一个字符」."""
    for mark in ("\\", "%", "_"):
        text = text.replace(mark, f"\\{mark}")
    return text


def lines_of(db: sqlite3.Connection, scope: str, mid: str) -> set[str]:
    """图里某条消息的原文行节点 (按主键前缀查, 不扫表)."""
    prefix = like_escape(f"{KIND_LINE}{SEP}{scope}{SEP}{mid}{SEP}")
    return {
        str(row[0])
        for row in db.execute(
            "SELECT node FROM support_current WHERE user_id=? AND node LIKE ? ESCAPE '\\'",
            (scope, f"{prefix}%"),
        ).fetchall()
    }


def _structure(db: sqlite3.Connection, scope: str, rev: int, plan: Plan) -> None:
    """结构变过的组: 可见的组带出新节点与待推导的结论; 已不可见的组可能让节点离图."""
    candidates: set[str] = set()
    for group_id in pending_edits(db, scope):
        row = db.execute(
            "SELECT conclusion,root,known_rev,revoked_rev FROM support_groups "
            "WHERE user_id=? AND group_id=?",
            (scope, group_id),
        ).fetchone()
        if row is None:
            plan.rebuild = True  # 整组被删: 无从知道少了哪些节点。
            return
        plan.edited.append(group_id)
        premises = [
            str(member[0])
            for member in db.execute(
                "SELECT premise FROM support_members WHERE user_id=? AND group_id=?",
                (scope, group_id),
            ).fetchall()
        ]
        nodes = {str(row[0]), *premises, *loads_list(row[1])}
        if row[2] <= rev and (row[3] < 0 or row[3] > rev):
            plan.conclusions.add(str(row[0]))
            plan.fresh |= nodes - indexed(db, scope, nodes)
        else:
            candidates |= nodes
    for node in sorted(candidates):
        # 仍被别的可见组引用的留在图里 (作为结论的要重新推导), 再无人引用的离图。
        role = referenced(db, scope, node, rev)
        if role == "conclusion":
            plan.conclusions.add(node)
        elif not role:
            plan.gone.add(node)


def plan_changes(
    db: sqlite3.Connection, scope: str, since: int, rev: int, trust_at: int
) -> Plan:
    """列出 ``since`` 之后 (到 ``rev`` 为止) 的变更所波及的节点."""
    plan = Plan()
    _structure(db, scope, rev, plan)
    if plan.rebuild:
        return plan
    decided = {
        str(row[0])
        for row in db.execute(
            "SELECT DISTINCT node FROM support_decisions WHERE user_id=? AND revision>? "
            "AND revision<=?",
            (scope, since, rev),
        ).fetchall()
    }
    nodes = decided | _facts(db, scope, since, rev) | _lines(db, scope, since, rev)
    plan.seeds |= indexed(db, scope, nodes - plan.gone)
    _trusted(db, scope, trust_at, plan)
    plan.seeds -= plan.gone | plan.fresh
    return plan


__all__ = ["BATCH", "Plan", "indexed", "lines_of", "plan_changes"]
