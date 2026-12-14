"""控制台写操作审计流水：只追加的 SQLite 存储与动作 / 操作者派生。

``/api`` 下每一条变更请求（POST / PUT / PATCH / DELETE）都会留下一行记录，
包括被能力开关拒绝（403）与失败的请求，因此审计表是控制台唯一的持久痕迹。
写入永远不能影响请求本身：任何落盘失败都只记 warning。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dmsa.console.pagination import PageParams, paginate
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.audit")

#: 审计库文件名（落在 ``settings.jobs_root`` 下）。
AUDIT_FILE = "audit.sqlite"
TABLE = "console_audit"
COLUMNS = (
    "id",
    "created_at",
    "actor",
    "action",
    "method",
    "path",
    "scope",
    "status",
    "ok",
    "duration_ms",
    "detail",
)
_INSERT_COLUMNS = COLUMNS[1:]
_TEXT_COLUMNS = ("created_at", "actor", "action", "method", "path", "scope", "detail")
_SCHEMA = (
    f"CREATE TABLE IF NOT EXISTS {TABLE} ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, actor TEXT, action TEXT, "
    "method TEXT, path TEXT, scope TEXT, status INTEGER, ok INTEGER, duration_ms INTEGER, "
    "detail TEXT)"
)
#: 需要审计的变更方法。
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
#: 请求体缓冲硬上限：超过后不再解析 scope，剩余字节继续流式转发。
MAX_BODY_BYTES = 64 * 1024
#: 错误原因文本上限。
MAX_DETAIL_CHARS = 500
#: scope 文本上限（与写接口的字段长度一致）。
MAX_SCOPE_CHARS = 200

_FORGET_PATH = "/api/governance/forget"
_CANCEL_PATTERN = re.compile(r"^/api/eval/jobs/[^/]+/cancel$")
_TOKEN_SCHEMES = frozenset({"bearer", "token"})


@dataclass(frozen=True)
class AuditFilters:
    """审计查询过滤条件：空串与 ``None`` 表示不过滤。"""

    action: str = ""
    scope: str = ""
    status: int | None = None


def derive_action(method: str, path: str) -> str:
    """把请求映射成审计动作名；未单独命名的接口退化成 ``http.<method>``。"""
    verb = method.upper()
    normalized = path.rstrip("/") or "/"
    if verb == "POST" and normalized == _FORGET_PATH:
        return "governance.forget"
    if verb == "POST" and _CANCEL_PATTERN.match(normalized):
        return "eval.jobs.cancel"
    return f"http.{verb.lower()}"


def derive_actor(authorization: str) -> str:
    """从 Authorization 头派生匿名操作者标识；无 bearer 令牌时记为 ``local``。"""
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() not in _TOKEN_SCHEMES:
        return "local"
    secret = parts[1].strip()
    if not secret:
        return "local"
    return f"token:{hashlib.sha256(secret.encode('utf-8')).hexdigest()[:8]}"


def extract_scope(query_scope: str, body: bytes) -> str:
    """优先从 JSON 请求体取 ``scope``；无法解析时回退到查询串。"""
    if body:
        try:
            parsed = json.loads(body.decode("utf-8"))
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            value = parsed.get("scope")
            if isinstance(value, str) and value:
                return value[:MAX_SCOPE_CHARS]
    return query_scope[:MAX_SCOPE_CHARS]


def extract_detail(body: bytes) -> str:
    """从错误响应体里取出可读原因；非 JSON 对象或缺 ``detail`` 时返回空串。"""
    if not body:
        return ""
    try:
        parsed = json.loads(body.decode("utf-8", errors="replace"))
    except ValueError:
        return ""
    if isinstance(parsed, dict) and isinstance(parsed.get("detail"), str):
        return str(parsed["detail"])[:MAX_DETAIL_CHARS]
    return ""


def _where(filters: AuditFilters) -> tuple[str, tuple[Any, ...]]:
    """组装过滤条件；空值不参与过滤。"""
    clauses: list[str] = []
    values: list[Any] = []
    if filters.action:
        clauses.append("action = ?")
        values.append(filters.action)
    if filters.scope:
        clauses.append("scope = ?")
        values.append(filters.scope)
    if filters.status is not None:
        clauses.append("status = ?")
        values.append(filters.status)
    if not clauses:
        return "", ()
    return f" WHERE {' AND '.join(clauses)}", tuple(values)


def _item(row: sqlite3.Row) -> dict[str, Any]:
    """把一行审计记录转换成可 JSON 序列化的字典。"""
    data: dict[str, Any] = {column: row[column] for column in COLUMNS}
    for column in _TEXT_COLUMNS:
        data[column] = str(data[column] or "")
    data["id"] = int(data["id"] or 0)
    data["status"] = int(data["status"] or 0)
    data["ok"] = bool(data["ok"])
    data["duration_ms"] = int(data["duration_ms"] or 0)
    return data


def _rows(db: sqlite3.Connection, identities: list[int]) -> list[dict[str, Any]]:
    """按 ID 批量读取整行并保持传入顺序；空列表时不查库。"""
    if not identities:
        return []
    marks = ", ".join("?" for _ in identities)
    sql = f"SELECT {', '.join(COLUMNS)} FROM {TABLE} WHERE id IN ({marks})"
    found = {int(row["id"]): _item(row) for row in db.execute(sql, tuple(identities))}
    return [found[identity] for identity in identities if identity in found]


class ConsoleAuditStore:
    """审计流水的 SQLite 存储：只追加，每次读写各开一条连接。"""

    def __init__(self, path: Path) -> None:
        """建库建表；父目录缺失时先创建，失败时降级为不可用。"""
        self._path = Path(path)
        self._lock = threading.RLock()
        self._available = True
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._path, timeout=5.0)) as db:
                db.execute(_SCHEMA)
                db.commit()
        except (OSError, sqlite3.Error) as exc:
            self._available = False
            _logger.warning("console audit trail disabled", error_type=type(exc).__name__)

    @property
    def available(self) -> bool:
        """审计库当前是否可用。"""
        return self._available

    def append(self, row: dict[str, Any]) -> None:
        """追加一行审计记录；任何失败都只记 warning，绝不抛错。"""
        if not self._available:
            return
        marks = ", ".join("?" for _ in _INSERT_COLUMNS)
        sql = f"INSERT INTO {TABLE} ({', '.join(_INSERT_COLUMNS)}) VALUES ({marks})"
        values = tuple(row.get(column) for column in _INSERT_COLUMNS)
        try:
            with self._lock, closing(sqlite3.connect(self._path, timeout=5.0)) as db:
                db.execute(sql, values)
                db.commit()
        except (OSError, sqlite3.Error) as exc:
            _logger.warning(
                "console audit write failed",
                action=str(row.get("action", "")),
                error_type=type(exc).__name__,
            )

    def page(self, filters: AuditFilters, params: PageParams) -> dict[str, Any]:
        """按过滤条件返回统一分页信封；库不可用或读失败时返回空信封。

        先按 id 倒序取 ID 列表再切页，只为当前页加载整行，避免审计表变大后
        每次查询都把全部记录读进内存。
        """
        if not self._available:
            return self._empty(params)
        clause, values = _where(filters)
        sql = f"SELECT id FROM {TABLE}{clause} ORDER BY id DESC"
        try:
            with self._lock, closing(sqlite3.connect(self._path, timeout=5.0)) as db:
                db.row_factory = sqlite3.Row
                identities = [int(row["id"]) for row in db.execute(sql, values)]
                envelope = paginate(identities, params)
                envelope["items"] = _rows(db, list(envelope["items"]))
        except sqlite3.Error as exc:
            _logger.warning("console audit read failed", error_type=type(exc).__name__)
            return self._empty(params)
        envelope["available"] = True
        return envelope

    @staticmethod
    def _empty(params: PageParams) -> dict[str, Any]:
        """返回 ``available: false`` 的空分页信封。"""
        envelope = paginate([], params)
        envelope["available"] = False
        return envelope
