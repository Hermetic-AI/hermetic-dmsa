"""任务结果读取与显式标签写入。

标签内容完全由调用方给出：这里不推断相关性、不从命中里自动挑证据、不补全
``relevant_ids``。``rsi_feedback`` 表没有标注人列，因此标注人写入审计事件
``feedback_labeled``，与标签同事务语义地留痕。
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

from dmsa.console.services.rsi_store import parse_ids, require_scope, rows, tables
from dmsa.errors import ConsoleError
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.policy import OfflineRSIError
from dmsa.inspect.memory_browser_data import _connect_readonly
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.rsi_labels")

OUTCOMES = ("success", "failure")
FEEDBACK_KINDS = (
    "coarse_chunk",
    "exact_miss",
    "identifier_confusion",
    "missing_context",
    "missing_relation",
    "missing_structure",
    "redundancy",
    "stale_evidence",
    "superseded_evidence",
    "overclaimed_verification",
    "unknown",
)


def task_results(path: Path, scope: str) -> dict[str, Any]:
    """返回 scope 内如实上报的任务结果与成功失败计数。"""
    scope = require_scope(scope)
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = "rsi_task_results" in present
        found = rows(
            db,
            present,
            "rsi_task_results",
            "SELECT task_id, trace_id, outcome, tests_passed, files_changed, tokens, "
            "latency_ms, detail, created_at FROM rsi_task_results WHERE scope=? "
            "ORDER BY created_at, task_id",
            (scope,),
        )
    items = [
        {
            "task_id": str(row["task_id"]),
            "trace_id": str(row["trace_id"]),
            "outcome": str(row["outcome"]),
            "tests_passed": int(row["tests_passed"]),
            "files_changed": parse_ids(row["files_changed"]),
            "tokens": int(row["tokens"]),
            "latency_ms": int(row["latency_ms"]),
            "detail": str(row["detail"] or ""),
            "created_at": str(row["created_at"] or ""),
        }
        for row in found
    ]
    return {
        "scope": scope,
        "available": available,
        "items": items,
        "total": len(items),
        "summary": {
            "total": len(items),
            "success": sum(1 for item in items if item["outcome"] == "success"),
            "failure": sum(1 for item in items if item["outcome"] == "failure"),
        },
    }


def _text(body: dict[str, Any], key: str) -> str:
    """取出请求体里必填的非空文本字段。"""
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConsoleError(f"{key} must be nonempty text")
    return value


def record_feedback(path: Path, body: dict[str, Any]) -> dict[str, Any]:
    """写入调用方显式给出的标签并记录标注人；不推断任何相关性。

    ``relevant_ids`` 必须出现在请求体里：缺字段直接报错，绝不用命中列表或
    任务成败补全，否则回放门禁会被伪造的标签骗过。
    """
    if not isinstance(body, dict):
        raise ConsoleError("request body must be an object")
    scope = require_scope(_text(body, "scope"))
    trace_id = _text(body, "trace_id")
    labeled_by = _text(body, "labeled_by")
    outcome = _text(body, "outcome")
    kind = _text(body, "kind")
    if outcome not in OUTCOMES:
        raise ConsoleError(f"outcome must be one of {list(OUTCOMES)}")
    if kind not in FEEDBACK_KINDS:
        raise ConsoleError(f"kind must be one of {list(FEEDBACK_KINDS)}")
    if "relevant_ids" not in body:
        raise ConsoleError("relevant_ids must be supplied explicitly by the caller")
    relevant = body["relevant_ids"]
    if not isinstance(relevant, list) or any(
        not isinstance(item, str) or not item.strip() for item in relevant
    ):
        raise ConsoleError("relevant_ids must be an explicit list of evidence IDs")
    store = RetrievalFeedbackStore(path)
    try:
        try:
            saved, attribution = store.feedback_with_attribution(
                scope, trace_id, outcome, kind, [str(item) for item in relevant]
            )
        except OfflineRSIError as exc:
            raise ConsoleError(exc.message) from exc
        store.event(
            scope,
            "feedback_labeled",
            {
                "trace_id": trace_id,
                "outcome": outcome,
                "kind": kind,
                "relevant_ids": sorted({str(item) for item in relevant}),
                "labeled_by": labeled_by,
                "stored": saved,
            },
        )
    finally:
        store.close()
    _logger.info(
        "console feedback recorded",
        scope=scope,
        trace_id=trace_id,
        stored=saved,
        labeled_by=labeled_by,
    )
    return {
        "scope": scope,
        "trace_id": trace_id,
        "stored": saved,
        "labeled_by": labeled_by,
        "outcome": outcome,
        "kind": kind,
        "relevant_ids": sorted({str(item) for item in relevant}),
        "attribution": attribution,
    }
