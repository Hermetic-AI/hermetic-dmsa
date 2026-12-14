"""评测产物摘要：把形状不统一的产物压缩成可安全比较的统一结构。

摘要只提取「能安全比较」的字段：类型、运行元数据、扁平数值指标与行数。
任何情况下 ``official_score`` 都强制为 ``None``。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from dmsa.console.serializers import with_official_badge

if TYPE_CHECKING:
    from dmsa.console.services.eval_index import RunRef

_CODING_KEYS = (
    "evidence_recall",
    "ndcg",
    "misleading_memory_rate",
    "localization_accuracy",
    "agent_reported_resolved_rate",
    "mean_tokens",
    "total_cost_usd",
)
_LOWER_IS_BETTER = ("misleading", "ms", "token", "cost", "error", "latency")


def _numbers(value: Any, prefix: str = "", depth: int = 0) -> dict[str, float]:
    """把嵌套结构里的数值叶子摊平成 ``a.b`` 形式的字典。"""
    out: dict[str, float] = {}
    if depth > 2 or isinstance(value, bool):
        return out
    if isinstance(value, (int, float)):
        return {prefix: float(value)} if prefix else out
    if isinstance(value, dict):
        for key, item in value.items():
            if len(out) >= 40:
                break
            name = f"{prefix}.{key}" if prefix else str(key)
            out.update(_numbers(item, name, depth + 1))
    return out


def _detect_kind(payload: dict[str, Any]) -> str:
    """识别产物类型。"""
    if "metrics_by_arm_and_noise" in payload or "noise_levels" in payload:
        return "coding"
    metrics = payload.get("metrics")
    if isinstance(metrics, dict) and "overall" in metrics:
        return "vertical"
    if isinstance(payload.get("summary"), dict):
        return "selftest"
    return "generic"


def _headline(kind: str, payload: dict[str, Any]) -> dict[str, float]:
    """提取用于对比与榜单的关键指标。"""
    metrics = payload.get("metrics")
    if kind == "coding" and isinstance(metrics, dict):
        return {
            key: float(metrics[key])
            for key in _CODING_KEYS
            if isinstance(metrics.get(key), (int, float))
        }
    if kind == "vertical" and isinstance(metrics, dict):
        overall = metrics.get("overall")
        if isinstance(overall, dict) and overall:
            arm = next(iter(overall))
            return _numbers(overall[arm], prefix=str(arm))
        return {}
    if kind == "selftest":
        out: dict[str, float] = {}
        summary = payload.get("summary")
        if isinstance(summary, dict):
            for arm, arm_data in summary.items():
                overall = arm_data.get("overall") if isinstance(arm_data, dict) else None
                if isinstance(overall, dict):
                    out.update(_numbers(overall, prefix=str(arm)))
        return out
    return _numbers(metrics if isinstance(metrics, dict) else {})


def _row_count(payload: dict[str, Any]) -> int:
    """统计逐任务行数。"""
    rows = payload.get("rows")
    if isinstance(rows, list):
        return len(rows)
    levels = payload.get("noise_levels")
    if isinstance(levels, dict):
        return sum(len(value) for value in levels.values() if isinstance(value, list))
    runs = payload.get("runs")
    return len(runs) if isinstance(runs, list) else 0


def summarize(ref: RunRef, payload: dict[str, Any]) -> dict[str, Any]:
    """把产物压缩成统一摘要。"""
    kind = _detect_kind(payload)
    metadata = payload.get("run_metadata")
    raw_metrics = payload.get("metrics")
    return with_official_badge(
        {
            "run_id": ref.run_id,
            "file": ref.path.name,
            "size_bytes": ref.size,
            "modified_at": ref.mtime,
            "kind": kind,
            "schema_version": payload.get("schema_version"),
            "evaluation_type": payload.get("evaluation_type"),
            "run_metadata": metadata if isinstance(metadata, dict) else {},
            "metrics": _numbers(raw_metrics if isinstance(raw_metrics, dict) else {}),
            "headline": _headline(kind, payload),
            "row_count": _row_count(payload),
            "has_rows": _row_count(payload) > 0,
            "has_matrix": "metrics_by_arm_and_noise" in payload,
        }
    )


def higher_is_better(metric: str) -> bool:
    """判断指标方向：延迟、token、成本、误导率越低越好。"""
    lowered = metric.lower()
    return not any(token in lowered for token in _LOWER_IS_BETTER)
