"""连接状态、配置有效性和后台检查。在单机控制台内共享任务。"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import RLock

from dmsa.console.comparison.config import ENV, check_service, params
from dmsa.console.comparison.store import Json, Store, encode, uid
from dmsa.errors import ConsoleError, ConsoleForbiddenError

GOOD = {"online", "local", "unsupported"}
ACTIVE = {"queued", "running"}


def digest(data: Json) -> str:
    """规范化配置，不向客户端公开凭据或环境变量的值。"""
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def version(system: Json) -> str:
    """显示名与版本标签不参与连通性判定。"""
    conn = system["connection"]
    keys = [m[1] for v in conn.get("headers", {}).values() if (m := ENV.fullmatch(v))]
    stamps: list[int] = []
    if conn.get("arm") in ("mem0", "memobase"):
        keys.append(conn["arm"].upper() + "_API_KEY")
        if conn["arm"] == "memobase":
            pointer = Path.home() / ".dmsa" / "memobase-env-path"
            try:
                stamps = [
                    pointer.stat().st_mtime_ns,
                    Path(pointer.read_text(encoding="utf-8-sig").strip()).stat().st_mtime_ns,
                ]
            except (OSError, UnicodeError, ValueError):
                stamps = [-1]
    return digest(
        {
            "adapter": system["adapter_type"],
            "connection": conn,
            "mapping": system["payload_mapping"],
            "params": system["default_params"],
            "credentials": [os.getenv(k) for k in keys],
            "files": stamps,
        }
    )


def configured(system: Json, top: int | None) -> Json:
    """应用临时 Top K，不更改注册项目。"""
    if top is None or top == system["default_params"].get("top_k", 5):
        return system
    return {**system, "default_params": params({**system["default_params"], "top_k": top})}


def read(db: sqlite3.Connection, system: Json) -> Json:
    """按项目和配置读取摘要，旧配置不能覆盖新配置。"""
    row = db.execute(
        "SELECT body FROM system_checks WHERE system_id=? AND fingerprint=?",
        (system["id"], version(system)),
    ).fetchone()
    return json.loads(row[0]) if row else {}


def save(db: sqlite3.Connection, system: Json, data: Json) -> None:
    """数据库只保存脱敏摘要，不写入测试原文。"""
    db.execute(
        "INSERT OR REPLACE INTO system_checks VALUES(?,?,?)",
        (system["id"], version(system), encode(data)),
    )


def summary(db: sqlite3.Connection, system: Json) -> Json:
    """当前可用性与上次完整测试相互独立。"""
    data = read(db, system)
    if (
        not data
        and db.execute("SELECT 1 FROM system_checks WHERE system_id=?", (system["id"],)).fetchone()
    ):
        data["changed"] = True
    light = data.get("light", {})
    data["ready"] = bool(
        data.get("state") not in ACTIVE
        and data.get("last", {}).get("ok")
        and light.get("state", "unsupported") in GOOD
    )
    if data.get("state") == "running":
        data["stage"] = STAGES.get(data["id"], "connect")
    return data


STAGES: dict[str, str] = {}


def validate(db: sqlite3.Connection, system: Json, ticket: object) -> None:
    """向导提交前校验配置和任务标识，旧 API 不要求票据。"""
    data = summary(db, system)
    if not data["ready"] or not ticket or data["last"]["id"] != ticket:
        raise ConsoleError("项目配置或连接状态已变化，请重新验证所选项目")


class Checks:
    """后台独立于页面生命周期，重复请求复用同一个任务。"""

    def __init__(self, store: Store, models: bool, jobs: bool) -> None:
        """控制台重启只回收中断任务，不重放模型调用。"""
        self.store = store
        self.models = models
        self.lock = RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dry-run")
        self.light_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="light")
        self.tasks: dict[str, Future[Json]] = {}
        self.pending: set[str] = set()
        if jobs and store.path.exists():
            with store.open(True) as db:
                for key, fp, raw in db.execute("SELECT * FROM system_checks").fetchall():
                    data = json.loads(raw)
                    if data.get("state") in ACTIVE:
                        data.update(
                            state="interrupted",
                            last={
                                "ok": False,
                                "at": time.time(),
                                "error": "后台已重启，测试中断，请核实清理后重试",
                            },
                        )
                        db.execute(
                            "UPDATE system_checks SET body=? WHERE system_id=? AND fingerprint=?",
                            (encode(data), key, fp),
                        )

    def full(self, system: Json, probe: Callable[[Json], Json]) -> Future[Json]:
        """同步接口与异步接口共用同一队列。"""
        check_service(system, self.models)
        key = system["id"] + version(system)
        with self.lock:
            existing = self.tasks.get(key)
            if existing and not existing.done():
                return existing
            job = uid("check")
            with self.store.open(True) as db:
                data = read(db, system)
                data.update(id=job, state="queued", started=time.time())
                save(db, system, data)
            future = self.pool.submit(self._run, system, job, probe)
            self.tasks[key] = future
            future.add_done_callback(lambda done: self._forget(key, done))
            return future

    def _forget(self, key: str, done: Future[Json]) -> None:
        with self.lock:
            if self.tasks.get(key) is done:
                del self.tasks[key]

    def _run(self, system: Json, job: str, probe: Callable[[Json], Json]) -> Json:
        start = time.time()
        with self.store.open(True) as db:
            data = read(db, system)
            if data.get("id") != job:
                raise ConsoleError("项目已失效")
            data.update(state="running", started=start)
            save(db, system, data)
        result: Json = {"ok": False, "error_message": "测试进程不可用，请检查依赖和凭据"}
        try:
            result = probe({**system, "_check_id": job})
            return result
        finally:
            steps = [
                {k: s.get(k) for k in ("step", "ok", "elapsed_ms")} for s in result.get("steps", [])
            ]
            now = time.time()
            last = {
                "id": job,
                "ok": bool(result.get("ok")),
                "at": now,
                "steps": steps,
                "elapsed_ms": round(1000 * (now - start)),
                "hits": len(result.get("memories") or []),
                "error": result.get("error_message"),
            }
            STAGES.pop(job, None)
            with self.store.open(True) as db:
                data = read(db, system)
                if data.get("id") == job:
                    data.update(state="done", last=last)
                    if last["ok"]:
                        data["passed_at"] = now
                        data.pop("light", None)
                    save(db, system, data)

    def light(self, systems: list[Json], run: Callable[[list[Json]], Json], interval: int) -> None:
        """一个批次只检查一次相同依赖，跨标签页复用冷却时间。"""
        groups: dict[str, list[Json]] = {}
        with self.lock, self.store.open(True) as db:
            for s in systems:
                key = s["id"] + version(s)
                prev = read(db, s).get("light", {})
                delay = (
                    max(interval, min(300, 5 * 2 ** min(prev.get("failures", 0), 6)))
                    if interval
                    else 0
                )
                if interval and prev.get("state") == "unstable":
                    delay = 4
                if key in self.pending or time.time() - prev.get("at", 0) < delay:
                    continue
                try:
                    check_service(s, self.models)
                except ConsoleForbiddenError:
                    data = read(db, s)
                    data["light"] = {"at": time.time(), "state": "disabled"}
                    save(db, s, data)
                    continue
                self.pending.add(key)
                groups.setdefault(digest(s["connection"]), []).append(s)
            if groups:
                self.light_pool.submit(self._light, groups, run)

    def _light(self, groups: dict[str, list[Json]], run: Callable[[list[Json]], Json]) -> None:
        try:
            results = run([g[0] for g in groups.values()])
            with self.store.open(True) as db:
                for group in groups.values():
                    state = results.get(group[0]["id"], "unknown")
                    for s in group:
                        if not db.execute(
                            "SELECT 1 FROM systems WHERE id=?", (s["id"],)
                        ).fetchone():
                            continue
                        data = read(db, s)
                        prev = data.get("light", {})
                        failures = 0 if state in GOOD else prev.get("failures", 0) + 1
                        status = (
                            "unstable"
                            if state in ("offline", "timeout") and failures == 1
                            else state
                        )
                        data["light"] = {"state": status, "at": time.time(), "failures": failures}
                        save(db, s, data)
        finally:
            with self.lock:
                for group in groups.values():
                    for s in group:
                        self.pending.discard(s["id"] + version(s))
