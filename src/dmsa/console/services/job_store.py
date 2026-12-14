"""后台任务记录模型、历史持久化与日志读写。

任务记录落在 ``settings.jobs_root / "jobs.sqlite"``：控制台重启后仍能列出历史
任务、读取磁盘上的日志，并把上次遗留的 running / queued 记录改判为失败。
参数矩阵编排见 :mod:`dmsa.console.services.job_matrix`。
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dmsa.errors import ConsoleError
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.job_store")

MAX_LOG_CHUNK = 20000
DEFAULT_MAX_JOBS = 8
RESTART_ERROR = "interrupted by restart"
QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"
STATUSES = (QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED)
TABLE = "console_jobs"
_COLUMNS = (
    "job_id",
    "kind",
    "name",
    "status",
    "argv",
    "params",
    "started_at",
    "queued_at",
    "finished_at",
    "exit_code",
    "error",
    "result",
    "log_path",
    "batch_id",
)
_SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {TABLE} ("
    "job_id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL, "
    "argv TEXT NOT NULL, params TEXT NOT NULL, started_at REAL NOT NULL, queued_at REAL, "
    "finished_at REAL, exit_code INTEGER, error TEXT, result TEXT, log_path TEXT, batch_id TEXT)"
)


@dataclass
class JobRecord:
    """单个任务的运行状态：既服务内存调度，也提供落盘字段。"""

    job_id: str
    kind: str
    name: str
    status: str = RUNNING
    argv: tuple[str, ...] = ()
    params: dict[str, Any] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)
    queued_at: float | None = None
    finished_at: float | None = None
    exit_code: int | None = None
    error: str | None = None
    result: dict[str, Any] | None = None
    log_path: Path | None = None
    batch_id: str | None = None
    process: subprocess.Popen[bytes] | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def apply(self, changes: dict[str, Any]) -> dict[str, Any]:
        """在记录锁内应用字段变更并返回落盘字段。"""
        with self.lock:
            for key, value in changes.items():
                setattr(self, key, value)
            return self._fields()

    def finish_process(self, code: int) -> dict[str, Any]:
        """子进程退出后落状态；已被取消的任务保持取消。"""
        with self.lock:
            self.exit_code = code
            self.finished_at = time.time()
            if self.status == RUNNING:
                self.status = SUCCEEDED if code == 0 else FAILED
            return self._fields()

    def snapshot(self, queue_position: int | None = None) -> dict[str, Any]:
        """返回可 JSON 序列化的状态快照（不含本机日志绝对路径）。"""
        with self.lock:
            log_path = self.log_path
            body = self._fields()
        body.pop("log_path")
        body["argv"] = list(body["argv"])
        body["params"] = dict(body["params"])
        body["log_available"] = log_path is not None and log_path.is_file()
        body["queue_position"] = queue_position
        return body

    def _fields(self) -> dict[str, Any]:
        """返回落盘字段；调用方必须已持有记录锁。"""
        return {name: getattr(self, name) for name in _COLUMNS}


class JobStore:
    """任务记录的 SQLite 持久化：每次读写各开一条连接，线程之间不共享游标。"""

    def __init__(self, path: Path) -> None:
        """建库建表；父目录缺失时先创建，失败时降级为纯内存模式。"""
        self._path = Path(path)
        self._enabled = True
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._path, timeout=5.0)) as db:
                db.execute(_SCHEMA)
                db.commit()
        except (OSError, sqlite3.Error) as exc:
            self._enabled = False
            _logger.warning("console job history disabled", error_type=type(exc).__name__)

    def save(self, row: dict[str, Any]) -> None:
        """写入或覆盖一条任务记录。"""
        if not self._enabled:
            return
        marks = ", ".join("?" for _ in _COLUMNS)
        values = tuple(_encode(row.get(column)) for column in _COLUMNS)
        try:
            with closing(sqlite3.connect(self._path, timeout=5.0)) as db:
                db.execute(
                    f"INSERT OR REPLACE INTO {TABLE} ({', '.join(_COLUMNS)}) VALUES ({marks})",
                    values,
                )
                db.commit()
        except sqlite3.Error as exc:
            raise ConsoleError("cannot persist console job record") from exc

    def load(self) -> list[dict[str, Any]]:
        """按启动时间升序返回全部历史记录。"""
        if not self._enabled:
            return []
        try:
            with closing(sqlite3.connect(self._path, timeout=5.0)) as db:
                db.row_factory = sqlite3.Row
                found = db.execute(
                    f"SELECT {', '.join(_COLUMNS)} FROM {TABLE} ORDER BY started_at"
                ).fetchall()
        except sqlite3.Error as exc:
            raise ConsoleError("cannot read console job history") from exc
        return [_decode(row) for row in found]


def _encode(value: Any) -> Any:
    """把字段编码成 SQLite 可存储的标量。"""
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return value


def _decode(row: sqlite3.Row) -> dict[str, Any]:
    """把一行记录还原成任务字段；JSON 列损坏时按空值处理。"""
    data: dict[str, Any] = {column: row[column] for column in _COLUMNS}
    data["argv"] = _loads(data["argv"], [])
    data["params"] = _loads(data["params"], {})
    data["result"] = _loads(data["result"], {}) if data["result"] else None
    data["log_path"] = Path(str(data["log_path"])) if data["log_path"] else None
    return data


def _loads(raw: Any, fallback: Any) -> Any:
    """解析 JSON 列；内容损坏或类型不符时回退到 fallback。"""
    try:
        parsed = json.loads(raw) if isinstance(raw, str) and raw else fallback
    except ValueError:
        return fallback
    return parsed if isinstance(parsed, type(fallback)) else fallback


def record_from_row(row: dict[str, Any]) -> JobRecord:
    """把一行历史记录还原成任务记录（进程句柄与锁重新创建）。"""
    record = JobRecord(**{name: row[name] for name in _COLUMNS})
    record.argv = tuple(str(part) for part in record.argv)
    record.started_at = float(record.started_at or time.time())
    return record


def load_records(store: JobStore) -> list[JobRecord]:
    """加载历史记录；读库失败时返回空列表。

    上次进程遗留的 running / queued 记录一律改判为失败并回写库，避免重启后
    出现永远跑不完的幽灵任务。
    """
    try:
        records = [record_from_row(row) for row in store.load()]
        for record in records:
            if record.status in (RUNNING, QUEUED):
                changes = {"status": FAILED, "error": RESTART_ERROR, "finished_at": time.time()}
                store.save(record.apply(changes))
    except ConsoleError as exc:
        _logger.warning("console job history unavailable", error_type=type(exc).__name__)
        return []
    return records


def read_log(path: Path | None, offset: int = 0, limit: int = MAX_LOG_CHUNK) -> dict[str, Any]:
    """从指定偏移读取日志片段；日志缺失时返回空信封。"""
    if path is None or not path.is_file():
        return {"offset": 0, "text": "", "size": 0, "eof": True}
    size = path.stat().st_size
    start = max(0, min(int(offset), size))
    with path.open("rb") as handle:
        handle.seek(start)
        chunk = handle.read(min(max(int(limit), 1), MAX_LOG_CHUNK))
    return {
        "offset": start + len(chunk),
        "text": chunk.decode("utf-8", errors="replace"),
        "size": size,
        "eof": start + len(chunk) >= size,
    }


def append_log(path: Path | None, text: str) -> None:
    """追加日志文本；写入失败只记日志，不影响任务状态。"""
    if path is None:  # pragma: no cover - 防御
        return
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except OSError:  # pragma: no cover - 磁盘异常
        _logger.warning("console job log write failed", file=path.name)
