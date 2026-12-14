"""评测产物整形：详情（不含逐任务行）与服务端分页行读取。

产物体积差异很大（LongMemEval 的行数组可达 1.4 MB），因此详情只返回聚合
矩阵与每个噪声档的行数；逐任务行由 :func:`rows_page` 按需切片。分页只收集
当前页并继续计数，不会把整份行数组复制进响应。大产物走 sqlite sidecar
（见 :mod:`dmsa.console.services.eval_sidecar`），分页信封与内存路径完全一致。
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from dmsa.console.pagination import DEFAULT_PAGE_SIZE, PageParams
from dmsa.console.serializers import jsonable, with_official_badge
from dmsa.console.services import eval_rows
from dmsa.console.services.eval_index import ResultIndex, RunRef, summarize
from dmsa.console.services.eval_types import declared_type, resolve_type

_MATRIX_KEYS = (
    "metrics_by_arm_and_noise",
    "metrics_by_task_kind",
    "noise_degradation_low_to_high",
)


def level_counts(payload: dict[str, Any]) -> dict[str, int]:
    """返回每个噪声档的行数，不含行本身。"""
    levels = payload.get("noise_levels")
    if not isinstance(levels, dict):
        return {}
    return {str(level): len(rows) for level, rows in levels.items() if isinstance(rows, list)}


def evaluation_type(payload: dict[str, Any]) -> str:
    """返回产物声明的评测类型；缺失时标记为 ``unknown``。"""
    return declared_type(payload)


def resolve_evaluation_type(index: ResultIndex, summary: dict[str, Any]) -> str:
    """返回某个运行真实的评测类型。

    索引摘要里的 ``evaluation_type`` 往往只是 ``unknown``，因此按
    payload 声明 → ``run_metadata`` → 产物形状 → ``unknown`` 的顺序回退，
    保证按类型筛选可用。``index`` 保留在签名里以兼容既有调用方：摘要已包含
    解析所需的全部字段，不再需要重新加载产物。
    """
    return resolve_type(summary)


def detail(
    run_id: str,
    payload: dict[str, Any],
    summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """返回产物详情：摘要 + 聚合矩阵 + 每档噪声行数。

    逐任务行永远不会内联进详情，前端必须走 :func:`rows_page` 分页读取。
    未提供摘要时按占位引用推导，调用方（API 层）总是传入真实摘要。
    """
    base = summary if summary is not None else summarize(_placeholder_ref(run_id), payload)
    metrics = payload.get("metrics")
    body: dict[str, Any] = {
        "run_id": run_id,
        "evaluation_type": evaluation_type(payload),
        "summary": base,
        "metrics_detail": metrics if isinstance(metrics, dict) else {},
        "noise_levels": level_counts(payload),
    }
    for key in _MATRIX_KEYS:
        value = payload.get(key)
        body[key] = value if isinstance(value, dict) else {}
    shaped: dict[str, Any] = jsonable(body)
    return with_official_badge(shaped)


def rows_page(
    payload: dict[str, Any],
    arm: str = "",
    kind: str = "",
    noise: str = "",
    params: PageParams | None = None,
    question_type: str = "",
) -> dict[str, Any]:
    """按筛选条件对逐任务行做服务端分页，返回统一分页信封。

    同时支持 coding 产物（``noise_levels[档位]`` 行列表，行内可选 ``arm``）、
    vertical 产物（``rows`` 列表，按 ``question_type`` / ``arm`` 过滤）与
    selftest 产物（``runs`` 列表）。行来源优先级与
    :func:`dmsa.console.services.eval_summary.summarize` 的行数口径一致，
    因此不带筛选时 ``total`` 等于摘要里的 ``row_count``。
    """
    return _page(
        eval_rows.iter_rows(payload),
        evaluation_type(payload),
        arm,
        kind,
        noise,
        question_type,
        params,
    )


def rows_page_indexed(
    index: ResultIndex,
    run_id: str,
    arm: str = "",
    kind: str = "",
    noise: str = "",
    params: PageParams | None = None,
    question_type: str = "",
) -> dict[str, Any]:
    """按 run_id 分页读取逐任务行；大产物优先读 sidecar 索引。

    与 :func:`rows_page` 返回完全相同的分页信封，只是数据源可能来自 sidecar。
    """
    source, declared = index.rows(run_id)
    return _page(source, declared, arm, kind, noise, question_type, params)


def _page(
    source: Iterable[tuple[str, dict[str, Any]]],
    declared: str,
    arm: str,
    kind: str,
    noise: str,
    question_type: str,
    params: PageParams | None,
) -> dict[str, Any]:
    """单遍扫描数据源并组装统一分页信封。"""
    page = params if params is not None else PageParams(1, DEFAULT_PAGE_SIZE)
    items, total = eval_rows.page_rows(
        source, arm, kind, noise, question_type, page.offset, page.page_size
    )
    body: dict[str, Any] = jsonable(
        {
            "items": items,
            "total": total,
            "page": page.page,
            "page_size": page.page_size,
            "pages": max(1, (total + page.page_size - 1) // page.page_size),
            "filters": {
                "arm": arm,
                "kind": kind,
                "noise": noise,
                "question_type": question_type,
            },
            "evaluation_type": declared,
        }
    )
    return with_official_badge(body)


def _placeholder_ref(run_id: str) -> RunRef:
    """调用方未提供摘要时使用的占位引用（体积与时间未知）。"""
    return RunRef(run_id=run_id, path=Path(f"{run_id}.json"), size=0, mtime=0.0)
