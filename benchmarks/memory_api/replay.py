"""反事实评测的 HTTP 回放引擎。

口径:

* 只用 ``POST /add`` 与 ``POST /search`` 两个接口, 不新增字段、不改契约;
* 每一侧从**全新的临时 SQLite** 开始, 两侧互不共享数据库;
* 请求顺序固定: 先按顺序写入, 再按顺序检索;
* 默认 SearchPolicy、无向量模型、无 RSI, 不开启任何外部模型;
* 每次交互都留下原始记录（请求摘要、状态码、耗时、命中正文）, 汇总数字必须
  能从这些记录重新算出来。

回放器**只读题目文件**, 不读答案文件: 标准答案不会进入被测系统。
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from benchmarks.memory_api.spec import CaseSpec, SideSpec, digest
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

# 评测用的一次性本地凭据: 每次运行随机生成, 不写进任何落盘文件。
API_KEY = secrets.token_urlsafe(24)


@dataclass
class SideResult:
    """一侧回放的结果。"""

    case_id: str
    side: str
    records: list[dict[str, Any]] = field(default_factory=list)
    hits: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    db_stats: dict[str, Any] = field(default_factory=dict)
    features: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """导出为可写入 JSON 的记录。"""
        return {
            "case_id": self.case_id,
            "side": self.side,
            "records": self.records,
            "hits": self.hits,
            "errors": self.errors,
            "db_stats": self.db_stats,
            "features": self.features,
        }


@contextmanager
def feature_environment(values: Mapping[str, str]) -> Iterator[None]:
    """临时设置功能开关环境变量。

    产品的共享加载工厂 (``dmsa.memory.kernel.features``) 只在**没有显式传入
    策略**时读环境变量, 因此回放刻意不传策略, 让开关走生产同一条路径。
    """
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update({key: str(value) for key, value in values.items()})
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _db_stats(path: Path) -> dict[str, Any]:
    """记录数据库状态（只统计规模与摘要, 不读取内容做判定）。"""
    if not path.exists():
        return {"path_exists": False}
    connection = sqlite3.connect(path)
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        ]
        counts = {}
        for name in names:
            if name.startswith("sqlite_"):
                continue
            counts[name] = int(connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
    finally:
        connection.close()
    return {
        "path_exists": True,
        "bytes": path.stat().st_size,
        "table_rows": counts,
    }


def _post(client: TestClient, path: str, payload: dict[str, Any]) -> tuple[int, Any, str | None]:
    """发一次请求, 返回 (状态码, 解析后的 JSON, 错误描述)。"""
    try:
        response = client.post(path, json=payload)
    except Exception as exc:
        return 0, None, f"{type(exc).__name__}: {exc}"
    if response.status_code >= 400:
        return response.status_code, None, f"HTTP {response.status_code}"
    try:
        return response.status_code, response.json(), None
    except ValueError:
        return response.status_code, None, "响应不是合法 JSON"


def replay_side(
    side: SideSpec,
    *,
    case_id: str,
    side_name: str,
    workdir: Path,
    label: str,
    feature_env: Mapping[str, str] | None = None,
) -> SideResult:
    """回放一侧: 全新临时库, 先写后查。

    ``feature_env`` 是本次实验组打开的分项开关环境变量（与产品共享工厂
    ``dmsa.memory.kernel.features`` 的口径一致）。回放**不显式传入策略**,
    让开关由产品自己的加载工厂读入, 走的是生产同一条路径。
    """
    from dmsa.mcp_server.http.app import create_app
    from dmsa.memory import CodingMemory

    workdir.mkdir(parents=True, exist_ok=True)
    db_path = workdir / f"{label}.sqlite"
    result = SideResult(case_id=case_id, side=side_name)
    with feature_environment(feature_env or {}):
        # 必须在开关环境变量生效**之后**构造实例: 策略是在 CodingMemory 构造时
        # 由共享工厂一次性读入的。
        memory = CodingMemory(db_path)
        with TestClient(
            create_app(memory, API_KEY), headers={"X-Api-Key": API_KEY}
        ) as client:
            status_response = client.get("/status")
            if status_response.status_code == 200:
                result.features = dict(status_response.json().get("features", {}))
            for index, add in enumerate(side.adds):
                started = time.perf_counter()
                status, body, error = _post(client, "/add", add)
                elapsed = (time.perf_counter() - started) * 1000
                result.records.append(
                    {
                        "case_id": case_id,
                        "side": side_name,
                        "op": "add",
                        "index": index,
                        "request_id": add["request_id"],
                        "request": dict(add),
                        "request_digest": digest(add),
                        "status_code": status,
                        "latency_ms": round(elapsed, 3),
                        "error": error,
                        "response_digest": digest(body) if body is not None else None,
                    }
                )
            for index, search in enumerate(side.searches):
                probe_id = search["probe_id"]
                request = search["request"]
                started = time.perf_counter()
                status, body, error = _post(client, "/search", request)
                elapsed = (time.perf_counter() - started) * 1000
                hits = list(body.get("data", [])) if isinstance(body, dict) else []
                result.records.append(
                    {
                        "case_id": case_id,
                        "side": side_name,
                        "op": "search",
                        "index": index,
                        "probe_id": probe_id,
                        "request": dict(request),
                        "request_digest": digest(request),
                        "status_code": status,
                        "latency_ms": round(elapsed, 3),
                        "error": error,
                        "hit_count": len(hits),
                        "hits": hits,
                        "response_digest": digest(body) if body is not None else None,
                    }
                )
                if error is not None:
                    result.errors[probe_id] = error
                else:
                    result.hits[probe_id] = hits
        memory.close()
    result.db_stats = _db_stats(db_path)
    return result


def replay_case(
    case: CaseSpec, workdir: Path, feature_env: Mapping[str, str] | None = None
) -> tuple[SideResult, SideResult]:
    """回放一道题的两侧（两侧各用独立数据库）。"""
    left = replay_side(
        case.left,
        case_id=case.case_id,
        side_name="left",
        workdir=workdir,
        label=f"{case.case_id}-left",
        feature_env=feature_env,
    )
    right = replay_side(
        case.right,
        case_id=case.case_id,
        side_name="right",
        workdir=workdir,
        label=f"{case.case_id}-right",
        feature_env=feature_env,
    )
    return left, right


def replay_diagnostic(entry: dict[str, Any], workdir: Path) -> SideResult:
    """回放一条归档诊断记录（只记录, 不判分）。"""
    adds = tuple(
        {
            "request_id": str(add["request_id"]),
            "user_id": str(add["user_id"]),
            "session_id": str(add["session_id"]),
            "repo": "",
            "messages": list(add["messages"]),
        }
        for add in entry["adds"]
    )
    searches = tuple(
        {"probe_id": item["probe_id"], "request": dict(item["request"])}
        for item in entry["searches"]
    )
    side = SideSpec(adds=adds, searches=searches)
    return replay_side(
        side,
        case_id=str(entry["case_id"]),
        side_name="diagnostic",
        workdir=workdir,
        label=f"{entry['case_id']}-diag",
    )


def replay_all(
    cases: list[CaseSpec], workdir: Path, feature_env: Mapping[str, str] | None = None
) -> tuple[list[SideResult], list[SideResult]]:
    """回放全部题目, 返回 (左, 右) 两侧结果。"""
    lefts: list[SideResult] = []
    rights: list[SideResult] = []
    for case in cases:
        left, right = replay_case(case, workdir, feature_env)
        lefts.append(left)
        rights.append(right)
    return lefts, rights


__all__ = [
    "API_KEY",
    "SideResult",
    "replay_all",
    "replay_case",
    "replay_diagnostic",
    "replay_side",
]


if __name__ == "__main__":
    from benchmarks.memory_api.cli import main

    raise SystemExit(main())
