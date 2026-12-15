"""影子回放 (05E): 提案只在数据库的临时副本里生效, 与独立全量构图对照.

调用方显式构造任务 (:func:`make_task`) 并调用 :func:`replay`: 把任务交给供给器, 逐份核对回包。
通过的提案在**临时副本**里登记成候选依赖组并回放对照 (:mod:`support_shadow_replay`);
正式库不新增任何依赖边, 只多一行影子记录, 落在独立的 ``support_shadow`` 表, 随作用域清理
一并删除。

**触发点没有接进写入路径**: 产品的写入路径不调用本模块, 也没有任何入口替调用方选题 (哪条
结论、给哪些候选前提)。目前只有评测工具在写入之后、写锁之外调用; 将来接入时由上层决定
档位与选题, ``support_state`` 档位 2 是留给它的约定, 本模块自己不读档位。

默认关闭: 未注册供给器时本模块是空操作 —— 没有客户端、没有任务、没有派生投影。供给器
由上层工厂注入 (固定回包或真实模型); 本模块只做超时与时序核对: 迟到 (版本已变)、作用域
已清、供给器已撤 (撤权、关闭) 与超时的回包一律丢弃, 不得扩大权限或覆盖来源。传给供给器
的只有临时编号与文字, 编号到正式节点的映射留在程序里。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from dmsa.memory.kernel.support_nodes import KIND_CHUNK, SupportError, as_node
from dmsa.memory.kernel.support_proposal import (
    SHADOW_ONLY,
    Item,
    ProposalInput,
    parse_proposal,
    task_key,
    validate,
)
from dmsa.memory.kernel.support_shadow_replay import compare
from dmsa.memory.kernel.support_store import scope_revision
from dmsa.observability import observe_count

SHADOW_SCHEMA = """
            CREATE TABLE IF NOT EXISTS support_shadow(
              user_id TEXT NOT NULL, task_id TEXT NOT NULL, revision INTEGER NOT NULL,
              action TEXT NOT NULL, reason TEXT NOT NULL, call_ms REAL NOT NULL,
              model TEXT NOT NULL, prompt_version TEXT NOT NULL,
              report TEXT NOT NULL,
              PRIMARY KEY(user_id, task_id, revision));
"""


@dataclass(frozen=True)
class Task:
    """交给供给器的任务: 只有临时编号与文字; 编号到正式节点的映射留在程序里."""

    scope: str
    source: ProposalInput
    script: tuple[tuple[str, ...], ...]  # 每一步撤销哪些前提 (临时编号)
    mapping: Mapping[str, str]  # 临时编号 → 正式节点 ID
    revision: int
    model: str
    prompt_version: str
    day: str

    @property
    def key(self) -> str:
        """去重键: 作用域、版本、有效日、输入、模型指纹与协议版本一起绑定."""
        return task_key(
            self.scope,
            self.revision,
            self.source,
            model=self.model,
            prompt_version=self.prompt_version,
            day=self.day,
        )


@dataclass(frozen=True)
class Reply:
    """供给器的回包: 原样负载、它提交时的版本与耗时 (模型不判断可用性)."""

    payload: object
    submitted_revision: int
    call_ms: float = 0.0


# 供给器: 任务 → 回包, 由上层工厂注入; 登记时带上模型指纹与提示版本 (任务的键要用)。
Adapter = Callable[[Task], Reply | None]
Provider = tuple[Adapter, str, str]
_PROVIDER: Provider | None = None


def register_proposal_provider(adapter: Adapter, *, model: str, prompt_version: str) -> None:
    """注册提案供给器 (内部配置; 不改公共配置, 不建客户端 —— 客户端由注入方持有)."""
    global _PROVIDER
    _PROVIDER = (adapter, model, prompt_version)


def clear_proposal_provider() -> None:
    """注销供给器: 关闭影子实验, 此后不再消费任何旧任务."""
    global _PROVIDER
    _PROVIDER = None


def proposal_provider() -> Provider | None:
    """返回当前登记的供给器 (未登记为空, 即默认关闭)."""
    return _PROVIDER


def make_task(
    scope: str,
    conclusion: str,
    premises: Sequence[str],
    sources: Sequence[str],
    script: Sequence[Sequence[str]],
    revision: int,
    day: str,
    watch: Sequence[str] = (),
) -> Task:
    """用正式节点拼一个任务: 传给模型的只有临时编号与文字 (事实或原文行的正文).

    ``watch`` 是只进报告、不进输入的旁观节点 (W1、W2 …): 例如引用了结论的下游行,
    对照报告用它们的编号说明提案波及到了哪里。
    """
    if _PROVIDER is None:
        raise SupportError("no proposal provider registered")
    _, model, prompt_version = _PROVIDER
    labels = ["C", *(f"P{index}" for index in range(1, len(premises) + 1))]
    labels += [f"R{index}" for index in range(1, len(sources) + 1)]
    labels += [f"W{index}" for index in range(1, len(watch) + 1)]
    nodes = [conclusion, *premises, *sources, *watch]
    items: list[Item] = []
    for label, node in zip(labels, nodes, strict=True):
        parsed = as_node(node)
        if parsed.kind == KIND_CHUNK or not parsed.body:
            raise SupportError("shadow candidates must be fact or line nodes")
        if label[0] != "W":
            items.append(Item(label, parsed.body))
    size = 1 + len(premises)
    steps = tuple(tuple(step) for step in script)
    if not steps or not all(set(step) <= set(labels[1:size]) for step in steps):
        raise SupportError("script steps must name premises")
    return Task(
        scope,
        ProposalInput(items[0], tuple(items[1:size]), tuple(items[size:])),
        steps,
        dict(zip(labels, nodes, strict=True)),
        revision,
        model,
        prompt_version,
        day,
    )


def _ask(adapter: Adapter, task: Task, timeout_s: float) -> Reply | None:
    """在写锁之外调用供给器; 超时按没有回包处理, 迟到的结果不再消费."""
    box: list[Reply | None] = []

    def run() -> None:
        try:
            box.append(adapter(task))
        except Exception:  # 供给器的任何故障都只算这一次没有回包
            box.append(None)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout_s)
    return box[0] if box else None


def _alive(db: sqlite3.Connection, scope: str) -> bool:
    """作用域还在吗: 强制清除之后不再消费它的任何任务."""
    row = db.execute("SELECT 1 FROM requests WHERE user_id=? LIMIT 1", (scope,)).fetchone()
    return row is not None


def replay(store: Any, task: Task, *, timeout_s: float = 5.0) -> dict[str, Any]:
    """对一个任务做一次影子回放, 返回报告; 没有供给器时是空操作."""
    provider = _PROVIDER
    if provider is None:
        return {"action": "off", "reason": "no proposal provider", "task_id": task.key}
    adapter, model, prompt_version = provider
    result: dict[str, Any] = {
        "task_id": task.key,
        "revision": task.revision,
        "model": model,
        "prompt_version": prompt_version,
    }
    if (model, prompt_version) != (task.model, task.prompt_version):
        reply, missing = None, "provider changed since the task was made"
    else:
        reply, missing = _ask(adapter, task, timeout_s), "no reply before timeout"
    with store.lock:
        db = store.db
        _ensure(db)
        if reply is None:
            action, reason, call_ms = "discard", missing, 0.0
        elif not _alive(db, task.scope):
            action, reason, call_ms = "discard", "scope cleared", reply.call_ms
        else:
            checked = validate(
                task.source,
                reply.payload,
                submitted_revision=reply.submitted_revision,
                current_revision=scope_revision(db, task.scope),
            )
            action, reason, call_ms = checked.action, checked.reason, reply.call_ms
        if _PROVIDER is not provider and action != "discard":
            action, reason = "discard", "provider revoked while replying"  # 撤权或关闭
        result.update(action=action, reason=reason, call_ms=call_ms)
        if action == SHADOW_ONLY and reply is not None:
            result.update(compare(store, task, parse_proposal(reply.payload)))
        _record(db, task, result)
        db.commit()
    observe_count("dmsa.support.shadow", 1)
    observe_count(f"dmsa.support.shadow.{action}", 1)
    return result


def _ensure(db: sqlite3.Connection) -> None:
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='support_shadow'"
    ).fetchone():
        db.executescript(SHADOW_SCHEMA)


def _record(db: sqlite3.Connection, task: Task, result: Mapping[str, Any]) -> None:
    """写一行影子记录; 同任务同版本重放幂等覆盖."""
    db.execute(
        "INSERT INTO support_shadow VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(user_id, task_id, revision) DO UPDATE SET action=excluded.action, "
        "reason=excluded.reason, call_ms=excluded.call_ms, model=excluded.model, "
        "prompt_version=excluded.prompt_version, report=excluded.report",
        (
            task.scope,
            task.key,
            task.revision,
            result["action"],
            result["reason"],
            float(result.get("call_ms") or 0.0),
            result["model"],
            result["prompt_version"],
            json.dumps(result, ensure_ascii=False, sort_keys=True, default=str),
        ),
    )


def shadow_records(db: sqlite3.Connection, scope: str) -> list[dict[str, Any]]:
    """按版本返回影子记录 (只读入口, 交给评测与运维看拟变更与拒绝原因)."""
    _ensure(db)
    return [
        {
            "task_id": str(row["task_id"]),
            "revision": int(row["revision"]),
            "action": str(row["action"]),
            "reason": str(row["reason"]),
            "call_ms": float(row["call_ms"]),
            "model": str(row["model"]),
            "prompt_version": str(row["prompt_version"]),
            "report": json.loads(str(row["report"])),
        }
        for row in db.execute(
            "SELECT * FROM support_shadow WHERE user_id=? ORDER BY revision, task_id", (scope,)
        ).fetchall()
    ]


__all__ = [
    "SHADOW_SCHEMA",
    "Adapter",
    "Provider",
    "Reply",
    "Task",
    "clear_proposal_provider",
    "make_task",
    "proposal_provider",
    "register_proposal_provider",
    "replay",
    "shadow_records",
]
