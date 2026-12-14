"""评测产物行导入桥：把一行评测记录变成当前记忆库里可回放、可标注的轨迹。

导入只做三件事：按 ``case_id`` 或 ``row_index`` 读出产物行、派生查询正文、用控制台
自己的 RSI 检索在给定 scope 内真实回放一次，因此产生的轨迹落在这一个记忆库里，
可以直接提交反馈与回放。标签必须由调用方随后通过 ``POST /api/training/labels``
显式给出：这里绝不写、也不猜 ``relevant_ids``。审计事件只留查询的 SHA-256，
查询正文永远不进事件载荷。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from dmsa.console.services.eval_index import ResultIndex
from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import OfflineRSIError
from dmsa.memory import scope_key
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.training_import")

IMPORT_EVENT = "eval_case_imported"
DEFAULT_TOP_K = 5
#: 与 ``/api/search/rsi`` 的上限保持一致。
MAX_TOP_K = 100
#: 行内可作为样本标识的字段，按优先级排列。
CASE_ID_FIELDS = ("case_id", "task_id", "question_id", "id")
#: 行内可作为查询正文的字段，按优先级排列；``父.子`` 表示嵌套字段。
QUERY_FIELDS = ("query", "question", "prompt", "case.query", "task.query")


def _text(body: dict[str, Any], key: str) -> str:
    """取出请求体里必填的非空文本字段。"""
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConsoleError(f"{key} must be nonempty text")
    return value


def _optional_text(body: dict[str, Any], key: str) -> str:
    """取出可选文本字段；缺失或非文本时返回空串。"""
    value = body.get(key)
    return value if isinstance(value, str) and value.strip() else ""


def _lookup(row: dict[str, Any], field: str) -> str:
    """按 ``父.子`` 路径取出非空文本；缺失、非文本或空白时返回空串。"""
    value: Any = row
    for part in field.split("."):
        if not isinstance(value, dict):
            return ""
        value = value.get(part)
    return value.strip() if isinstance(value, str) else ""


def _row_ids(row: dict[str, Any]) -> set[str]:
    """返回行内全部可作为样本标识的取值。"""
    return {found for field in CASE_ID_FIELDS if (found := _lookup(row, field))}


def row_case_id(row: dict[str, Any]) -> str:
    """返回行内声明的样本标识；没有可用字段时返回空串。"""
    for field in CASE_ID_FIELDS:
        found = _lookup(row, field)
        if found:
            return found
    return ""


def derive_query(row: dict[str, Any], override: Any = None) -> str:
    """派生查询正文：显式覆盖优先，其次按产物行字段优先级取值。

    垂直评测行用 ``question``，coding 产物用 ``query`` 或 ``case.query``；两者都没有
    时必须由调用方显式给出 ``query``，否则报错而不是拿样本标识冒充查询。
    """
    if isinstance(override, str) and override.strip():
        return override
    for field in QUERY_FIELDS:
        found = _lookup(row, field)
        if found:
            return found
    raise ConsoleError("artifact row has no query text; pass query explicitly")


def resolve_row(
    index: ResultIndex, run_id: str, row_index: Any, case_id: str
) -> tuple[int, dict[str, Any]]:
    """按 ``case_id`` 或 ``row_index`` 定位产物行，返回 ``(行序, 行)``。

    行序与 ``GET /api/eval/runs/{run_id}/rows`` 的未筛选顺序一致；未知 run_id 由
    :class:`~dmsa.console.services.eval_index.ResultIndex` 抛
    :class:`~dmsa.errors.ConsoleError`。
    """
    if not case_id and (isinstance(row_index, bool) or not isinstance(row_index, int)):
        raise ConsoleError("row_index or case_id is required")
    source, _declared = index.rows(run_id)
    for position, (_level, row) in enumerate(source):
        if case_id:
            if case_id in _row_ids(row):
                return position, row
        elif position == row_index:
            return position, row
    raise ConsoleError("unknown case id in artifact" if case_id else "row_index out of range")


def _top_k(value: Any) -> int:
    """校验 top_k：必须是 1..MAX_TOP_K 的整数。"""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_TOP_K:
        raise ConsoleError(f"top_k must be an integer between 1 and {MAX_TOP_K}")
    return value


def _record_event(path: Path, scope: str, payload: dict[str, Any]) -> None:
    """写入导入审计事件；查询正文只留摘要。"""
    store = RetrievalFeedbackStore(path)
    try:
        store.event(scope, IMPORT_EVENT, payload)
    finally:
        store.close()


def import_eval_case(
    index: ResultIndex,
    rsi: IntegratedRSI,
    path: Path,
    body: dict[str, Any],
) -> dict[str, Any]:
    """把一行评测记录导入为当前记忆库的可标注轨迹。

    检索走与 ``POST /api/search/rsi`` 相同的协调器路径，稠密通道关闭以避免在
    未获模型授权时触发外部调用；``task_id`` 固定为 ``eval:{run_id}:{case_id}``。
    """
    if not isinstance(body, dict):
        raise ConsoleError("request body must be an object")
    run_id = _text(body, "run_id")
    scope = _text(body, "scope")
    user_id, repo = split_scope_key(scope, _optional_text(body, "repo"))
    top_k = _top_k(body.get("top_k", DEFAULT_TOP_K))
    position, row = resolve_row(
        index, run_id, body.get("row_index"), _optional_text(body, "case_id")
    )
    case_id = _optional_text(body, "case_id") or row_case_id(row)
    query = derive_query(row, body.get("query"))
    task_id = f"eval:{run_id}:{case_id or position}"
    try:
        payload = rsi.search(query, user_id, top_k, task_id, dense=False, repo=repo)
    except OfflineRSIError as exc:
        raise ConsoleError(exc.message) from exc
    trace_id = str(payload["trace_id"])
    _record_event(
        path,
        user_id,
        {
            "run_id": run_id,
            "row_index": position,
            "case_id": case_id,
            "query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(),
            "trace_id": trace_id,
            "scope": scope_key(user_id, repo),
        },
    )
    _logger.info("console eval case imported", run_id=run_id, trace_id=trace_id, scope=user_id)
    return {
        "trace_id": trace_id,
        "scope": scope,
        "query": query,
        "top_k": top_k,
        "hits": payload["data"],
        "source": {"run_id": run_id, "row_index": position, "case_id": case_id},
        "needs_label": True,
    }
