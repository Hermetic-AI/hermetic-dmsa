"""模型网关：使用本地 SQLite 在独立进程间发布配置。"""

import hashlib
import json
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from dmsa.errors import ConfigError
from dmsa.model_gateway.transport import call, endpoint
from dmsa.model_gateway.transport import save_key as save_key

FEATURES = {
    "gradient.fusion": "反馈融合",
    "rsi.explain": "策略解释",
    "eval.answer": "横评回答",
    "eval.judge": "横评裁判",
}


def discover(spec: dict[str, Any]) -> Any:
    """获取服务端模型列表。"""
    return call(spec, {}, True)


def assigned(feature: str) -> bool:
    """检查启动时是否已有显式分配。"""
    if not _path().is_file():
        return False
    with _db() as db:
        row = db.execute(
            "SELECT model FROM releases WHERE feature=? ORDER BY version DESC LIMIT 1",
            (feature,),
        ).fetchone()
        return bool(row and row[0])


def _path() -> Path:
    return Path(os.environ.get("DMSA_GATEWAY_DB", "~/.dmsa/model-gateway.sqlite")).expanduser()


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS models(id INTEGER PRIMARY KEY, "
                "spec TEXT UNIQUE, tested INTEGER DEFAULT 0)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS releases(version INTEGER PRIMARY KEY, "
                "feature TEXT, model INTEGER, created INTEGER)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS receipts(feature TEXT PRIMARY KEY, "
                "version INTEGER, ts INTEGER, ok INTEGER)"
            )
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise ConfigError("配置库写入冲突或不可用") from exc


def snapshot() -> dict[str, Any]:
    """查询登记、发布与真实调用回执。"""
    with _db() as db:
        db.execute("BEGIN")
        db.row_factory = sqlite3.Row
        return {
            "features": FEATURES,
            "connections": sorted(
                k[13:-4] for k in os.environ if k.startswith("DMSA_GATEWAY_") and k.endswith("_URL")
            ),
            "models": [
                dict(json.loads(s), id=i, tested=bool(t))
                for i, s, t in db.execute("SELECT * FROM models")
            ],
            "history": [
                dict(r) for r in db.execute("SELECT * FROM releases ORDER BY version DESC")
            ],
            "receipts": [dict(r) for r in db.execute("SELECT * FROM receipts")],
        }


def register(spec: dict[str, Any]) -> None:
    """登记不可变的模型配置。"""
    endpoint(spec["connection"])
    with _db() as db:
        db.execute("INSERT INTO models(spec) VALUES(?)", (json.dumps(spec, sort_keys=True),))


def probe(mid: int, data: dict[str, Any]) -> Any:
    """验证一次实际推理。"""
    with _db() as db:
        row = db.execute("SELECT spec FROM models WHERE id=?", (mid,)).fetchone()
        if not row:
            raise ConfigError("模型不存在")
        result = call(json.loads(row[0]), data)
        db.execute("UPDATE models SET tested=1 WHERE id=?", (mid,))
        return result


def publish(feature: str, mid: int, base: int) -> None:
    """按版本追加变更，零表示恢复原有配置。"""
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        if (
            feature not in FEATURES
            or base != db.execute("SELECT coalesce(max(version),0) FROM releases").fetchone()[0]
        ):
            raise ConfigError("功能无效或配置已变更，请刷新")
        if mid:
            row = db.execute("SELECT spec FROM models WHERE id=? AND tested=1", (mid,)).fetchone()
            if not row or json.loads(row[0])["kind"] != "chat":
                raise ConfigError("需要已测试的文本模型")
        db.execute(
            "INSERT INTO releases(feature,model,created) VALUES(?,?,?)",
            (feature, mid, int(time.time())),
        )


def freeze(feature: str) -> str:
    """锁定横评模型配置与连接地址，不复制凭据。"""
    with _db() as db:
        row = db.execute(
            "SELECT version,spec FROM releases LEFT JOIN models ON model=id "
            "WHERE feature=? ORDER BY version DESC LIMIT 1",
            (feature,),
        ).fetchone()
        if not row or not row[1] or feature not in {"eval.answer", "eval.judge"}:
            raise ConfigError("请先分配评测模型")
        return _signature(feature, row[0], row[1])


def _signature(feature: str, version: int, spec: str) -> str:
    model = json.loads(spec)
    url, _ = endpoint(model["connection"])
    digest = hashlib.sha256((spec + url).encode()).hexdigest()
    return f"@gateway:{feature}:{version}:{digest}"


def invoke(feature: str, data: dict[str, Any], *, frozen: str = "") -> str | None:
    """按本次请求取得分配，未接管时返回空值。"""
    if feature not in FEATURES:
        raise ConfigError("未知功能")
    if not frozen and not _path().is_file():
        return None
    version = 0
    if frozen:
        parts = frozen.split(":")
        if len(parts) != 4 or not parts[2].isdigit() or not 0 < int(parts[2]) < 2**63:
            raise ConfigError("无效的评测模型版本")
        version = int(parts[2])
    with _db() as db:
        row = db.execute(
            "SELECT version,model,spec FROM releases LEFT JOIN models "
            "ON models.id=releases.model WHERE feature=? AND (?=0 OR version=?) "
            "ORDER BY version DESC LIMIT 1",
            (feature, version, version),
        ).fetchone()
        if frozen and (not row or not row[1] or _signature(feature, row[0], row[2]) != frozen):
            raise ConfigError("评测模型配置发生变化")
        if not row or not row[1]:
            return None
        ok = False
        try:
            result = call(json.loads(row[2]), data)
            ok = True
            return str(result)
        finally:
            db.execute(
                "INSERT OR REPLACE INTO receipts VALUES(?,?,?,?)",
                (feature, row[0], int(time.time()), ok),
            )
