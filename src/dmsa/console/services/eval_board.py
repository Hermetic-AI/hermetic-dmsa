"""本地代理指标榜单：指标并集、类型解析、排名与未排名清单。

榜单永远不是官方成绩：``official_score`` 由调用方的口径徽章强制为 ``None``。
未指定指标时取覆盖运行最多的关键指标（并列取字典序最小），任何缺少该指标的
运行都会进入 ``unranked``，绝不静默丢弃。
"""

from __future__ import annotations

from typing import Any

from dmsa.console.services.eval_summary import higher_is_better
from dmsa.console.services.eval_types import resolve
from dmsa.errors import ConsoleError

REASON_METRIC_MISSING = "metric_not_available"


def _headline(summary: dict[str, Any]) -> dict[str, float]:
    """取出摘要里的关键指标；缺失或形状非法时视为空。"""
    headline = summary.get("headline")
    return headline if isinstance(headline, dict) else {}


def _metric_catalog(summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """统计全部运行的关键指标并集、覆盖次数、方向与涉及的评测类型。"""
    counts: dict[str, int] = {}
    types: dict[str, set[str]] = {}
    for summary in summaries:
        evaluation_type = resolve(summary)[0]
        for key in _headline(summary):
            counts[key] = counts.get(key, 0) + 1
            types.setdefault(key, set()).add(evaluation_type)
    return [
        {
            "key": key,
            "count": counts[key],
            "higher_is_better": higher_is_better(key),
            "evaluation_types": sorted(types[key]),
        }
        for key in sorted(counts)
    ]


def _choose_metric(catalog: list[dict[str, Any]], metric: str) -> str:
    """校验显式指标；未指定时取覆盖次数最多者，并列取字典序最小。"""
    if metric:
        if not any(item["key"] == metric for item in catalog):
            raise ConsoleError(f"unknown leaderboard metric: {metric}")
        return metric
    if not catalog:
        return ""
    best = min(catalog, key=lambda item: (-int(item["count"]), str(item["key"])))
    return str(best["key"])


def _ranked_row(
    summary: dict[str, Any],
    value: float,
    evaluation_type: str,
    source: str,
) -> dict[str, Any]:
    """构造一条已排名记录。"""
    return {
        "rank": 0,
        "run_id": summary["run_id"],
        "file": summary["file"],
        "kind": summary["kind"],
        "evaluation_type": evaluation_type,
        "evaluation_type_source": source,
        "value": value,
        "headline": _headline(summary),
        "row_count": summary["row_count"],
        "size_bytes": summary["size_bytes"],
        "modified_at": summary["modified_at"],
        "run_metadata": summary["run_metadata"],
    }


def _unranked_row(summary: dict[str, Any], evaluation_type: str) -> dict[str, Any]:
    """构造一条未排名记录，并给出该运行实际可用的指标。"""
    return {
        "run_id": summary["run_id"],
        "file": summary["file"],
        "kind": summary["kind"],
        "evaluation_type": evaluation_type,
        "reason": REASON_METRIC_MISSING,
        "available_metrics": sorted(_headline(summary)),
    }


def build_board(
    summaries: list[dict[str, Any]],
    metric: str = "",
    evaluation_type: str = "",
) -> dict[str, Any]:
    """按指标与评测类型构造榜单主体（不含口径徽章）。"""
    catalog = _metric_catalog(summaries)
    chosen = _choose_metric(catalog, metric)
    direction = higher_is_better(chosen)
    rows: list[dict[str, Any]] = []
    unranked: list[dict[str, Any]] = []
    for summary in summaries:
        resolved, source = resolve(summary)
        if evaluation_type and resolved != evaluation_type:
            continue
        headline = _headline(summary)
        if chosen and chosen in headline:
            rows.append(_ranked_row(summary, headline[chosen], resolved, source))
        else:
            unranked.append(_unranked_row(summary, resolved))
    # 先按 run_id 定序再按指标稳定排序：同值运行的先后完全确定。
    rows.sort(key=lambda item: str(item["run_id"]))
    rows.sort(key=lambda item: float(item["value"]), reverse=direction)
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    unranked.sort(key=lambda item: str(item["run_id"]))
    return {
        "metric": chosen,
        "higher_is_better": direction,
        "metrics": catalog,
        "evaluation_types": sorted({resolve(summary)[0] for summary in summaries}),
        "rows": rows,
        "unranked": unranked,
        "ranked": len(rows),
        "total": len(rows) + len(unranked),
    }
