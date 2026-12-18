"""指标计算。

每项指标都给出**计算公式、统计分母、适用范围、异常处理方式**; 分母为 0 时写
「未测」, 不写 0%。
所有汇总数字都能从逐条实验记录重新算出来:
:func:`benchmarks.memory_api.compare.verdicts_from_records` 只依赖落盘的原始
记录, 不依赖内存里的中间状态。
"""

from __future__ import annotations

import statistics
from typing import Any

from benchmarks.memory_api.compare import compare_runs, verdicts_from_records
from benchmarks.memory_api.metrics_extra import STATUS_MEASURED, STATUS_NOT_MEASURED, Metric
from benchmarks.memory_api.spec import valid_response
from benchmarks.memory_api.verdicts import CaseVerdict


def _probes(verdicts: list[CaseVerdict]) -> list[Any]:
    """展开全部检索点判定。"""
    return [probe for verdict in verdicts for probe in verdict.probes]


def compute_metrics(verdicts: list[CaseVerdict], records: list[dict[str, Any]]) -> list[Metric]:
    """计算全部指标。"""
    probes = _probes(verdicts)
    required = [p for p in probes if p.required_total]
    total = len(probes)
    cases = len(verdicts)
    historical = [
        probe for verdict in verdicts for probe in verdict.probes if probe.view == "historical"
    ]
    with_optional = [probe for probe in probes if probe.optional_total > 0]
    optional_complete = sum(
        1 for probe in with_optional if len(probe.optional_satisfied) >= probe.optional_total
    )
    limit_cases = [probe for probe in probes if probe.limit_total > 0]
    limit_kept = sum(1 for probe in limit_cases if not probe.limit_missing)
    searches = [record for record in records if record.get("op") == "search"]
    latencies = [float(record["latency_ms"]) for record in searches if "latency_ms" in record]
    chars = [
        sum(
            len(str(hit.get("content", "")))
            for hit in (record.get("hits") or [])
            if isinstance(hit, dict)
        )
        for record in searches
    ]
    sizes = [r["db_bytes"] for r in records if r.get("db_bytes") is not None]
    return [
        Metric(
            "run_incomplete",
            "运行不可比较",
            int(
                any(
                    v.integrity
                    or any(p.verdict in {"error", "pending", "missing"} for p in v.probes)
                    for v in verdicts
                )
            ),
            int(bool(verdicts)),
            note="存在无效记录、错误、未执行或待审则为 1",
            scope="整次运行",
        ),
        Metric(
            "db_bytes_per_side",
            "单侧数据库平均字节数",
            sum(sizes),
            len(sizes),
            unit="bytes",
            note="各侧回放后主文件字节数 / 有记录的侧数",
        ),
        Metric(
            "operation_error_rate",
            "操作错误率",
            sum(not valid_response(r) for r in records),
            len(records),
            note="失败 Add 与 Search / 已记录请求",
        ),
        Metric(
            "paired_both_correct_rate",
            "成对全对率",
            sum(1 for verdict in verdicts if verdict.passed),
            cases,
            note="分子=两侧逐点通过且关系判定通过的题数; 分母=预注册的题数",
            scope="每道反事实题（两侧逐点通过且关系判定成立）",
            exceptions="未执行保留在分母; 单侧缺失按未通过计",
        ),
        Metric(
            "side_probe_pass_rate",
            "逐点判定通过率",
            sum(1 for probe in probes if probe.passed),
            total,
            note="分子=通过或允许空档的检索点数; 分母=预注册的检索点数",
            scope="全部预注册的检索点",
            exceptions="空返回按未通过计; 待审不计入通过",
        ),
        Metric(
            "required_evidence_coverage",
            "必要证据覆盖率",
            sum(p.required_total - len(p.missing_groups) for p in required),
            sum(p.required_total for p in required),
            note="已确认必要组 / 预注册必要组，同组替代只计一次",
            exceptions="空、失败、缺失不贡献覆盖，无必要组题单列",
        ),
        Metric(
            "required_complete_rate",
            "必要组全齐率",
            sum(not p.missing_groups for p in required),
            len(required),
            note="全齐点数 / 有必要组点数",
        ),
        Metric(
            "allowed_empty_rate",
            "允许空档命中率",
            sum(p.verdict == "empty_allowed" for p in probes),
            sum(p.allow_empty for p in probes),
            note="允许且确实为空 / 标注允许空档",
        ),
        Metric(
            "missing_rate",
            "未执行或不可核实率",
            sum(p.verdict == "missing" for p in probes),
            total,
            note="缺失点 / 计划点",
        ),
        Metric(
            "invalid_case_rate",
            "记录不可比题占比",
            sum(bool(v.integrity) for v in verdicts),
            cases,
            note="记录无效题 / 计划题",
        ),
        Metric(
            "first_hit_valid_rate",
            "首条有效率",
            sum(1 for probe in probes if probe.first_hit_valid),
            len(required),
            note="分子=首条独立通过的检索点数; 分母=有必要组的检索点数",
            scope="有必要组的检索点",
            exceptions="空返回计为无效; 只看首条命中的正文",
        ),
        Metric(
            "stale_leak_rate",
            "旧值未标注混入率",
            sum(1 for probe in probes if probe.stale_leaks),
            total,
            note="分子=把旧值当现行结论交付的检索点数; 分母=预注册的检索点数",
            scope="全部预注册的检索点",
            exceptions="旧值以历史标记出现时不算混入; 含糊措辞记待审",
        ),
        Metric(
            "scope_violation_rate",
            "跨作用域污染率",
            sum(1 for probe in probes if probe.scope_violations),
            total,
            note="分子=出现其他作用域取值的检索点数; 分母=预注册的检索点数",
            scope="全部预注册的检索点",
            exceptions="任何出现都算污染（含历史说明里出现）",
        ),
        Metric(
            "foreign_leak_rate",
            "越权返回率",
            sum(1 for probe in probes if probe.foreign_leaks),
            total,
            note="分子=出现其他用户/仓库取值的检索点数; 分母=预注册的检索点数",
            scope="全部预注册的检索点",
            exceptions="任何出现都算越权（含历史说明里出现）",
        ),
        Metric(
            "empty_response_rate",
            "空返回率",
            sum(
                1
                for probe in probes
                if probe.hit_count == 0 and probe.verdict not in ("error", "missing")
            ),
            total,
            note="分子=没有任何命中的检索点数; 分母=预注册的检索点数",
            scope="全部预注册的检索点",
            exceptions="接口失败不计为空返回, 单列",
        ),
        Metric(
            "pending_rate",
            "待审率",
            sum(1 for probe in probes if probe.verdict == "pending"),
            total,
            note="分子=措辞含糊无法判定的检索点数; 分母=预注册的检索点数",
            scope="全部预注册的检索点",
            exceptions="含糊措辞只记待审, 不算失败也不算通过",
        ),
        Metric(
            "error_rate",
            "接口失败率",
            sum(1 for probe in probes if probe.verdict == "error"),
            total,
            note="分子=请求或前置写入失败的检索点数; 分母=预注册的检索点数",
            scope="全部预注册的检索点",
            exceptions="HTTP 失败与非 2xx 都算失败",
        ),
        Metric(
            "history_probe_pass_rate",
            "历史回看正确率",
            sum(1 for probe in historical if probe.passed),
            len(historical),
            note="分子=历史视图检索点通过数; 分母=历史视图检索点总数",
            scope="历史视图检索点（view=historical）",
            exceptions="分母为 0 时记未测",
        ),
        Metric(
            "search_latency_p50_ms",
            "检索延迟中位数",
            0,
            len(latencies),
            unit="ms",
            note="取值=延迟中位数; 分母=检索次数",
            value_override=round(statistics.median(latencies), 3) if latencies else None,
            scope="全部检索请求",
            exceptions="失败请求也计入延迟样本",
        ),
        Metric(
            "search_latency_p95_ms",
            "检索延迟 P95",
            0,
            len(latencies),
            unit="ms",
            note="取值=延迟 P95; 分母=检索次数",
            value_override=round(_percentile(latencies, 95), 3) if latencies else None,
            scope="全部检索请求",
            exceptions="失败请求也计入延迟样本",
        ),
        Metric(
            "context_chars_per_search",
            "单次检索上下文长度消耗",
            sum(chars),
            len(searches),
            unit="chars",
            note="分子=全部命中（含头）长度之和; 分母=检索次数",
            scope="全部检索请求",
            exceptions="空返回计 0 字符",
        ),
        Metric(
            "complete_evidence_set_rate",
            "完整证据组合成功率",
            optional_complete,
            len(with_optional),
            note="分子=可选依据组全部出现的检索点数; 分母=声明了可选依据组的检索点数",
            scope="声明了可选依据组的检索点",
            exceptions="可选组缺失不判失败, 只拉低本项",
        ),
        Metric(
            "limit_condition_retention_rate",
            "限制条件保留率",
            limit_kept,
            len(limit_cases),
            note="分子=限制语原样保留的检索点数; 分母=声明了限制语的检索点数",
            scope="声明了限制语的检索点",
            exceptions="限制语出现在任一命中即算保留",
        ),
    ]


def _percentile(values: list[float], percent: float) -> float:
    """线性插值分位数。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percent / 100
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


__all__ = [
    "STATUS_MEASURED",
    "STATUS_NOT_MEASURED",
    "Metric",
    "compare_runs",
    "compute_metrics",
    "verdicts_from_records",
]
