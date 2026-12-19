"""独立于记忆库和旧任务库的横评存储。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from dmsa.errors import ConsoleError

Json = dict[str, Any]
SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS datasets(id TEXT PRIMARY KEY, name TEXT, source TEXT, mapping TEXT);
CREATE TABLE IF NOT EXISTS splits(
 id TEXT PRIMARY KEY, dataset_id TEXT REFERENCES datasets, name TEXT, count INTEGER,
 seed INTEGER, UNIQUE(dataset_id,name));
CREATE TABLE IF NOT EXISTS samples(
 split_id TEXT REFERENCES splits, position INTEGER, case_id TEXT, category TEXT, body TEXT,
 PRIMARY KEY(split_id,position), UNIQUE(split_id,case_id));
CREATE INDEX IF NOT EXISTS category_idx ON samples(split_id,category);
CREATE TABLE IF NOT EXISTS systems(id TEXT PRIMARY KEY, config TEXT);
CREATE TABLE IF NOT EXISTS experiments(
 id TEXT PRIMARY KEY, name TEXT, split_id TEXT REFERENCES splits, evaluator TEXT,
 status TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, experiment_id TEXT REFERENCES experiments, system_id TEXT,
 snapshot TEXT, status TEXT, completed INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
 UNIQUE(experiment_id,system_id));
CREATE TABLE IF NOT EXISTS results(
 run_id TEXT REFERENCES runs, case_id TEXT, status TEXT, attempt INTEGER DEFAULT 0,
 f1 REAL, judge REAL, latency REAL, tokens INTEGER, detail TEXT,
 PRIMARY KEY(run_id,case_id));
CREATE INDEX IF NOT EXISTS progress_idx ON results(run_id,status);
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY, experiment_id TEXT REFERENCES experiments, body TEXT);
CREATE INDEX IF NOT EXISTS stream_idx ON events(experiment_id,seq);
PRAGMA user_version=1;
COMMIT;
"""


def uid(prefix: str) -> str:
    """生成路由、日志和命名空间通用的安全标识。"""
    return prefix + "_" + uuid4().hex


def encode(value: Any) -> str:
    """禁止非标准浮点值进入 API 和持久化记录。"""
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise ConsoleError("invalid JSON value") from exc


def one(db: sqlite3.Connection, sql: str, *args: Any) -> sqlite3.Row:
    """读取唯一资源，缺失时不回显入参。"""
    row: sqlite3.Row | None = db.execute(sql, args).fetchone()
    if row is None:
        raise ConsoleError("unknown comparison resource")
    return row


class Store:
    """每个请求独立连接，写事务串行化。"""

    def __init__(self, root: Path) -> None:
        """固定数据库和事件日志的共同根。"""
        self.root = root
        self.path = root / "comparison.sqlite"

    @contextmanager
    def open(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        """按需建表，未来版本禁止降级覆盖。"""
        self.root.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(SCHEMA)
            elif version != 1:
                raise ConsoleError("unsupported comparison schema")
            db.execute("""CREATE TABLE IF NOT EXISTS system_checks(
                system_id TEXT REFERENCES systems(id) ON DELETE CASCADE,
                fingerprint TEXT, body TEXT, PRIMARY KEY(system_id,fingerprint))""")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db


def progress(db: sqlite3.Connection, run: str) -> Json:
    """已完成只计成功题。"""
    return dict(
        one(
            db,
            """SELECT s.count AS total,r.completed,r.failed FROM runs r
            JOIN experiments e ON r.experiment_id=e.id JOIN splits s ON s.id=e.split_id
            WHERE r.id=?""",
            run,
        )
    )


def event(
    db: sqlite3.Connection, store: Store, run: str, kind: str, message: str, **extra: Any
) -> None:
    """同一写事务内分配 SSE 序号并追加每个运行的 JSONL 文件。"""
    row = one(db, "SELECT experiment_id,status,CURRENT_TIMESTAMP FROM runs WHERE id=?", run)
    exp, status, now = row
    body = encode(
        dict(
            type=kind,
            experiment_id=exp,
            run_id=run,
            status=status,
            timestamp=now,
            progress=progress(db, run),
            message=message,
            **extra,
        )
    )
    db.execute("INSERT INTO events(experiment_id,body) VALUES(?,?)", (exp, body))
    folder = store.root / "logs" / exp
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{run}.jsonl").open("a", encoding="utf-8") as out:
        out.write(body + "\n")
