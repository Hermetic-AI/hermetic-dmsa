"""显式注册的离线影子回放。默认关闭，正式库只写同版本实验报告。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from dmsa.memory.kernel.support_groups import _require_node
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
from dmsa.memory.kernel.support_shadow_replay import shadow_records as shadow_records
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
    grant: str
    experiment_version: str = "2"

    @property
    def inference_key(self) -> str:
        """去重键: 作用域、版本、有效日、输入、模型指纹与协议版本一起绑定."""
        return task_key(
            self.scope,
            self.revision,
            self.source,
            model=self.model,
            prompt_version=self.prompt_version,
            day=self.day,
        )

    @property
    def key(self) -> str:
        """实验记录绑定干预顺序和全部节点映射（含旁观者）。"""
        data = [
            self.inference_key,
            self.script,
            sorted(self.mapping.items()),
            self.experiment_version,
        ]
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()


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
_GUARD = threading.RLock()
_GRANT = uuid.uuid4().hex


def register_proposal_provider(adapter: Adapter, *, model: str, prompt_version: str) -> None:
    """注册提案供给器 (内部配置; 不改公共配置, 不建客户端 —— 客户端由注入方持有)."""
    global _PROVIDER
    with _GUARD:
        _PROVIDER = (adapter, model, prompt_version)


def clear_proposal_provider() -> None:
    """注销供给器: 关闭影子实验, 此后不再消费任何旧任务."""
    global _PROVIDER, _GRANT
    with _GUARD:
        _PROVIDER = None
        _GRANT = uuid.uuid4().hex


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
    with _GUARD:
        provider, grant = _PROVIDER, _GRANT
    if provider is None:
        raise SupportError("no proposal provider registered")
    _, model, prompt_version = provider
    labels = ["C", *(f"P{index}" for index in range(1, len(premises) + 1))]
    labels += [f"R{index}" for index in range(1, len(sources) + 1)]
    labels += [f"W{index}" for index in range(1, len(watch) + 1)]
    nodes = [conclusion, *premises, *sources, *watch]
    items: list[Item] = []
    for label, node in zip(labels, nodes, strict=True):
        parsed = as_node(node)
        if parsed.scope != scope or parsed.kind == KIND_CHUNK or not parsed.body:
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
        MappingProxyType(dict(zip(labels, nodes, strict=True))),
        revision,
        model,
        prompt_version,
        day,
        grant,
    )


def _invalid(db: sqlite3.Connection, task: Task, provider: Provider) -> str:
    """清除和普通写入都会推进持久版本。"""
    if _PROVIDER is not provider or task.grant != _GRANT:
        return "provider revoked while replying"
    if provider[1:] != (task.model, task.prompt_version):
        return "provider changed since the task was made"
    if not db.execute("SELECT 1 FROM requests WHERE user_id=? LIMIT 1", (task.scope,)).fetchone():
        return "scope cleared"
    current = scope_revision(db, task.scope)
    if current != task.revision:
        return f"submitted at {task.revision}, now at {current}"
    if any(as_node(node).scope != task.scope for node in task.mapping.values()):
        return "scope mismatch"
    if any(as_node(task.mapping[label]).body != body for label, body in task.source.ids.items()):
        return "source mismatch"
    try:
        for node in task.mapping.values():
            _require_node(db, task.scope, as_node(node))
    except SupportError:
        return "missing source"
    return ""


def _ask(store: Any, provider: Provider, task: Task, timeout_s: float) -> tuple[Reply | None, str]:
    """派发线程与删除争用同一 SQLite 写槽，提交即进入在途态。"""
    deadline = time.monotonic() + timeout_s
    box: list[tuple[Reply | None, str]] = []
    timeout = (None, "no reply before timeout")

    def run() -> None:
        try:
            with store.lock:
                db = store.db
                if db.in_transaction or time.monotonic() >= deadline:
                    return
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    with _GUARD:
                        reason = _invalid(db, task, provider)
                        if reason or time.monotonic() >= deadline:
                            box.append((None, reason) if reason else timeout)
                            return
                        db.commit()
            reply = provider[0](task)
            if reply is not None and time.monotonic() < deadline:
                box.append((reply, ""))
        except Exception:
            return

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(max(0, deadline - time.monotonic()))
    return box[0] if box else timeout


def replay(store: Any, task: Task, *, timeout_s: float = 5.0) -> dict[str, Any]:
    """供给器在写锁外执行，只有仍有权限的同版本结果可以落盘。"""
    provider = proposal_provider()
    if provider is None:
        return {"action": "off", "reason": "no proposal provider", "task_id": task.key}
    result: dict[str, Any] = {
        "task_id": task.key,
        "revision": task.revision,
        "model": task.model,
        "prompt_version": task.prompt_version,
        "action": "discard",
        "call_ms": 0.0,
    }
    reply, reason = _ask(store, provider, task, timeout_s)
    if reply is None:
        return dict(result, reason=reason)
    checked = validate(
        task.source,
        reply.payload,
        submitted_revision=reply.submitted_revision,
        current_revision=task.revision,
    )
    if checked.action == "discard":
        return dict(result, reason=checked.reason)
    with store.lock:
        db = store.db
        if db.in_transaction:
            return dict(result, reason="busy")
        with _GUARD:
            reason = _invalid(db, task, provider)
        if reason:
            return dict(result, reason=reason)
    try:
        details = (
            compare(store, task, parse_proposal(reply.payload))
            if checked.action == SHADOW_ONLY
            else {}
        )
    except SupportError as exc:
        return dict(result, reason=str(exc))
    with store.lock:
        if db.in_transaction:
            return dict(result, reason="busy")
        with db:
            db.execute("BEGIN IMMEDIATE")
            with _GUARD:
                reason = _invalid(db, task, provider)
                if reason:
                    return dict(result, reason=reason)
                db.execute(SHADOW_SCHEMA)
                result.update(
                    action=checked.action, reason=checked.reason, call_ms=reply.call_ms, **details
                )
                _record(db, task, result)
                db.commit()
    observe_count("dmsa.support.shadow", 1)
    observe_count(f"dmsa.support.shadow.{checked.action}", 1)
    return result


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
