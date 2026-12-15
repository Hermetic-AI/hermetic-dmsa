"""CodingMemory 门面上的证据状态接口: 依赖登记、显式决定、统一核验与增量同步.

门面方法只做作用域换算与加锁转交, 具体实现在同层的
:mod:`dmsa.memory.kernel.support_*` 里。其他方向与评测只需要这一层入口; 全部能力
不受 ``SearchPolicy.support_state`` 开关约束 —— 开关只决定检索路径是否按统一判定
过滤, 查询与登记本身随时可用。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from typing import Any

from dmsa.memory.coding.ids import scope_key
from dmsa.memory.coding.models import (
    require_identifier,
    require_optional_identifier,
    require_text,
)
from dmsa.memory.coding.search_flow import operation
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.kernel.support_groups import register_group
from dmsa.memory.kernel.support_nodes import Node, SupportError, as_node
from dmsa.memory.kernel.support_progress_store import allocate_revision, decide
from dmsa.memory.kernel.support_propagate import sync_support as _sync_support
from dmsa.memory.kernel.support_state import SupportContext, SupportVerdict, resolve_support
from dmsa.memory.kernel.support_verify import verify_index

# 节点的三种写法: 规范 ID、引用对象, 或 (消息 ID, 正文) 表示的一条事实 / 原文行。
NodeRef = Node | str | tuple[str, str]


def _node(db: sqlite3.Connection, scope: str, item: NodeRef) -> Node:
    """把调用方给的节点写法统一成带作用域的引用; 不在本作用域内的节点直接拒绝.

    ``(消息 ID, 正文)`` 形式: 正文是事实索引收录的事实时按事实编址, 否则按原文行编址。
    """
    if isinstance(item, tuple):
        mid, body = item
        indexed = db.execute(
            "SELECT 1 FROM temporal_facts WHERE user_id=? AND mid=? AND body=?", (scope, mid, body)
        ).fetchone()
        return Node.fact(scope, mid, body) if indexed else Node.line(scope, mid, body)
    node = as_node(item)
    if node.scope != scope:
        raise SupportError("support node is outside the requested scope")
    return node


class SupportApi:
    """CodingMemory 的证据状态能力: 登记依赖、显式决定、统一核验、同步与校验增量索引."""

    store: CodingStore

    def resolve_support(
        self,
        user_id: str,
        nodes: Iterable[NodeRef],
        *,
        repo: str = "",
        valid_at: str | None = None,
        known_rev: int | None = None,
        query: str = "",
    ) -> dict[str, SupportVerdict]:
        """统一核验: 每个断言或片段在该上下文下是有效、待补、争议还是撤销.

        给了 ``query`` (查询原文) 时叠上方向 01 的可见断言: 被取代、被撤回、落入例外
        窗口或与查询语境冲突的断言判为撤销, 带条件的断言不被同键的另一取值取代。
        """
        require_identifier(user_id, "user_id")
        require_optional_identifier(repo, "repo")
        scope = scope_key(user_id, repo)
        with operation(self.store):
            keys = [_node(self.store.db, scope, item).id for item in nodes]
            context = SupportContext(scope, valid_at, known_rev, bool(query), query)
            return resolve_support(self.store.db, context, keys)

    def register_support(
        self,
        user_id: str,
        conclusion: NodeRef,
        premises: Sequence[NodeRef],
        *,
        origin: str,
        repo: str = "",
        root: Sequence[NodeRef] | None = None,
        evidence: Sequence[str] = (),
        known_rev: int | None = None,
    ) -> str:
        """登记一条完整理由 (组内全必需); 同一结论登记多组即组间任选, 返回组号."""
        require_identifier(user_id, "user_id")
        require_optional_identifier(repo, "repo")
        scope = scope_key(user_id, repo)
        db = self.store.db
        with self.store.lock, db:
            db.execute("BEGIN IMMEDIATE")
            target = _node(db, scope, conclusion)
            members = [_node(db, scope, item) for item in premises]
            roots = [_node(db, scope, item) for item in root] if root else None
            return register_group(
                db,
                scope,
                target,
                members,
                origin=origin,
                root=roots,
                evidence=evidence,
                known_rev=known_rev,
            )

    def decide_support(
        self,
        user_id: str,
        node: NodeRef,
        action: str,
        *,
        repo: str = "",
        decided_by: str,
    ) -> int:
        """为一条断言、切片或原文行追加显式的撤销 / 恢复决定, 返回事件序号.

        ``action`` 取 ``"withdraw"`` 或 ``"restore"``; ``decided_by`` 记录作出决定的一方。
        决定占用作用域的一个新版本号 (口径与 Add 相同): 自该版本起生效, 更早的回看
        不受影响。直接撤销优先于派生支持 —— 依据仍然完整的结论不会因为依赖组而自动
        复活, 直到有明确的恢复决定。
        """
        require_identifier(user_id, "user_id")
        require_optional_identifier(repo, "repo")
        require_text(decided_by, "decided_by")
        scope = scope_key(user_id, repo)
        db = self.store.db
        with self.store.lock, db:
            db.execute("BEGIN IMMEDIATE")
            target = _node(db, scope, node).id
            revision = allocate_revision(db, scope)
            return decide(db, target, action, revision=revision, decided_by=decided_by)

    def sync_support(self, user_id: str, repo: str = "", *, force: bool = False) -> dict[str, Any]:
        """把增量索引追到当前坐标, 返回同步报告 (种子、受影响节点、实际变化)."""
        require_identifier(user_id, "user_id")
        require_optional_identifier(repo, "repo")
        scope = scope_key(user_id, repo)
        with operation(self.store):
            return _sync_support(self.store.db, scope, force=force).to_dict()

    def verify_support_index(self, user_id: str, repo: str = "") -> dict[str, Any]:
        """比对增量索引与独立全量重算, 返回不一致的节点清单."""
        require_identifier(user_id, "user_id")
        require_optional_identifier(repo, "repo")
        scope = scope_key(user_id, repo)
        with operation(self.store):
            return verify_index(self.store.db, scope)


__all__ = ["NodeRef", "SupportApi"]
