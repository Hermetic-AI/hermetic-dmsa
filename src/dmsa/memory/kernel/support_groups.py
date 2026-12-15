"""依赖登记: 完整证据组的写入、来源约束与合并 / 迁移账本的隐式组.

只有两类依赖可以进入正式图:

- ``system``: 系统自己生成的摘要。合并与跨仓库迁移把一组来源切片升格成一条派生
  条目时已经留了账本 (``memory_consolidations`` / ``memory_transfers``), 这里把账本
  读成「每个来源各成一组」的隐式组 —— 来源是同一条经验的多次独立出现, 不是转述;
- ``explicit``: 有原件可追溯的显式引用 —— 原文里的因果引用, 或调用方给出处登记。

两段文字相似不构成依赖; 没有登记依赖的普通原文按自身状态判定, 不算无依据。
同一结论的若干组之间任选一组完整, 所以「一条依据失效就停用」不会发生; 而一个组
内部缺一不可, 只剩半组理由的结论不能冒充仍有支持。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Sequence

from dmsa.memory.coding.consolidation_store import CONSOLIDATED_ROLE, DERIVED_ROLES
from dmsa.memory.kernel.support_nodes import (
    KIND_CHUNK,
    KIND_FACT,
    KIND_LINE,
    Node,
    SupportError,
    as_node,
    require_scope,
    slots,
)
from dmsa.memory.kernel.support_store import (
    UNREVOKED,
    Group,
    ensure_support_tables,
    groups_of,
    insert_group,
    scope_revision,
)

ORIGIN_SYSTEM = "system"
ORIGIN_EXPLICIT = "explicit"
ORIGINS = (ORIGIN_SYSTEM, ORIGIN_EXPLICIT)
# 一个组最多容纳的成员数: 超过说明调用方把整段对话当成了一个理由。
MAX_MEMBERS = 16


def _require_node(db: sqlite3.Connection, scope: str, node: Node) -> None:
    """节点必须真实存在于该作用域: 事实查 ``temporal_facts``, 切片查 ``chunks``, 原文行查消息."""
    if node.kind == KIND_FACT:
        row = db.execute(
            "SELECT 1 FROM temporal_facts WHERE user_id=? AND mid=? AND body=?",
            (scope, node.key, node.body),
        ).fetchone()
    elif node.kind == KIND_CHUNK:
        row = db.execute(
            "SELECT 1 FROM chunks WHERE user_id=? AND id=?", (scope, node.key)
        ).fetchone()
    elif node.kind == KIND_LINE:
        # 原文行必须是那条消息里完整的一行, 不接受只在一行中间出现的片段。
        found = db.execute(
            "SELECT content FROM messages WHERE user_id=? AND id=?", (scope, node.key)
        ).fetchone()
        lines = (line.strip() for line in str(found[0]).splitlines()) if found else ()
        row = found if node.body in lines else None
    else:
        raise SupportError("claim nodes can be registered once scope_revision is delivered")
    if row is None:
        raise SupportError("support node not found in scope")


def _source_ids(value: object) -> tuple[str, ...]:
    """把账本里的来源列表列还原成字符串元组; 解析失败按没有来源处理."""
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, ValueError):
        return ()
    return tuple(str(item) for item in parsed) if isinstance(parsed, list) else ()


def register_group(
    db: sqlite3.Connection,
    scope: str,
    conclusion: Node | str,
    premises: Sequence[Node | str],
    *,
    origin: str,
    root: Sequence[Node | str] | None = None,
    evidence: Sequence[str] = (),
    known_rev: int | None = None,
) -> str:
    """登记一条完整理由, 返回组号; 同一版本内重复登记幂等.

    ``premises`` 是这个理由的全部必要前提 (组内缺一不可); 同一结论登记多个组即
    「组间任选」。``root`` 是这条依赖所依据的来源根 (缺省取前提本身): 转述与原件共用
    一个根时把它写出来, 原件失效后这一组不能再单独支撑结论。``evidence`` 是登记
    依赖时的出处 (消息 ID 与原文区间)。边从 ``known_rev`` 起可见, 缺省取作用域当前
    版本; 不允许登记来自未来版本的边。
    """
    require_scope(scope)
    if origin not in ORIGINS:
        raise SupportError("support origin must be system or explicit")
    ensure_support_tables(db)
    target = as_node(conclusion)
    nodes = [as_node(item) for item in premises]
    sources = [as_node(item) for item in root] if root else nodes
    members = tuple(dict.fromkeys(item.id for item in nodes))
    if not members:
        raise SupportError("support group must have at least one premise")
    if len(members) > MAX_MEMBERS:
        raise SupportError(f"support group has more than {MAX_MEMBERS} premises")
    if target.id in members:
        raise SupportError("a conclusion cannot be its own premise")
    # 来源根与前提一样必须真实存在: 根失效时这一组不再支撑结论, 查无实据的根不能当根。
    for value in (*nodes, *sources, target):
        if value.scope != scope:
            raise SupportError("support edges must stay within one scope")
        _require_node(db, scope, value)
    current = scope_revision(db, scope)
    known = current if known_rev is None else known_rev
    if type(known) is not int or known < 0 or known > current:
        raise SupportError("known_rev must be between zero and the scope revision")
    roots = tuple(dict.fromkeys(item.id for item in sources))
    digest = hashlib.sha256(
        "\0".join((scope, target.id, *sorted(members), str(known))).encode()
    ).hexdigest()[:32]
    insert_group(
        db, scope, Group(digest, target.id, members, origin, roots, known, UNREVOKED), evidence
    )
    return digest


def revoke_group(
    db: sqlite3.Connection, scope: str, group_id: str, *, revision: int | None = None
) -> bool:
    """让一条依赖边从该版本起不再可见; 返回是否存在这样一条仍未撤销的边."""
    require_scope(scope)
    ensure_support_tables(db)
    current = scope_revision(db, scope)
    at = current if revision is None else revision
    if type(at) is not int or at < 0 or at > current:
        raise SupportError("revision must be between zero and the scope revision")
    cursor = db.execute(
        "UPDATE support_groups SET revoked_rev=? WHERE user_id=? AND group_id=? "
        "AND known_rev<=? AND (revoked_rev<0 OR revoked_rev>?)",
        (at, scope, group_id, at, at),
    )
    return cursor.rowcount > 0


def visible_groups(
    db: sqlite3.Connection, scope: str, conclusions: Sequence[str], known_rev: int
) -> dict[str, list[Group]]:
    """返回这些结论在该版本可见的全部依赖组 (正式登记 + 账本隐式组)."""
    found = groups_of(db, scope, conclusions, known_rev)
    chunk_ids = [
        node.key
        for node in map(as_node, conclusions)
        if node.kind == KIND_CHUNK and node.scope == scope
    ]
    for chunk_id, groups in ledger_groups(db, scope, chunk_ids, known_rev).items():
        found.setdefault(Node.chunk(scope, chunk_id).id, []).extend(groups)
    return found


def ledger_groups(
    db: sqlite3.Connection, scope: str, chunk_ids: Sequence[str], known_rev: int
) -> dict[str, list[Group]]:
    """把合并 / 迁移账本读成隐式组: 派生条目的每个来源各成一组.

    合并的来源与派生条目同作用域; 迁移的来源留在源作用域, 节点 ID 因此带着源
    作用域, 解析时按来源自己的作用域读取。只读取该版本已经写入的派生条目。
    """
    if not chunk_ids:
        return {}
    roles = ",".join("?" for _ in DERIVED_ROLES)
    found: dict[str, list[Group]] = {}
    rows = db.execute(
        "SELECT c.id,r.revision,c.role FROM chunks c "
        "JOIN requests r ON r.user_id=c.user_id AND r.request_id=c.request_id "
        f"WHERE c.user_id=? AND c.id IN ({slots(chunk_ids)}) AND r.revision<=? "
        f"AND c.role IN ({roles}) "
        "ORDER BY c.id",
        (scope, *chunk_ids, int(known_rev), *DERIVED_ROLES),
    ).fetchall()
    for row in rows:
        chunk_id, revision = str(row["id"]), int(row["revision"])
        conclusion = Node.chunk(scope, chunk_id).id
        if row["role"] == CONSOLIDATED_ROLE:
            ledger = [
                (scope, item["source_ids"])
                for item in db.execute(
                    "SELECT source_ids FROM memory_consolidations WHERE user_id=? AND chunk_id=?",
                    (scope, chunk_id),
                ).fetchall()
            ]
        else:
            ledger = [
                (str(item["source_scope"]), item["source_ids"])
                for item in db.execute(
                    "SELECT source_scope,source_ids FROM memory_transfers "
                    "WHERE user_id=? AND chunk_id=?",
                    (scope, chunk_id),
                ).fetchall()
            ]
        groups = found.setdefault(conclusion, [])
        for index, (source_scope, stored) in enumerate(ledger):
            require_scope(source_scope, "source scope")
            for ordinal, source in enumerate(_source_ids(stored)):
                member = Node.chunk(source_scope, source).id
                groups.append(
                    Group(
                        f"ledger:{chunk_id[:16]}:{index}:{ordinal}",
                        conclusion,
                        (member,),
                        ORIGIN_SYSTEM,
                        (member,),
                        revision,
                        UNREVOKED,
                    )
                )
    return found
