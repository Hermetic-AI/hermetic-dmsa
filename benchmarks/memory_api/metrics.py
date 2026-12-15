"""指标计算。

每项指标都给出**计算公式、统计分母、适用范围、异常处理方式**; 分母为 0 时写
「未测」, 不写 0%。
所有汇总数字都能从逐条实验记录重新算出来:
:func:`benchmarks.memory_api.compare.verdicts_from_records` 只依赖落盘的原始
记录, 不依赖内存里的中间状态。
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any

from benchmarks.memory_api.compare import compare_runs, verdicts_from_records
from benchmarks.memory_api.verdicts import CaseVerdict

STATUS_MEASURED = "measured"
STATUS_NOT_MEASURED = "未测"

# 通用的适用范围与异常处理口径, 具体指标在此基础上细化。
DEFAULT_SCOPE = "全部已执行的检索点"
DEFAULT_EXCEPTIONS = "分母为 0 时记未测; 接口失败与待审计入分母但单列"

@dataclass
class Metric:
    """一项指标: 分子、分母、取值、适用范围与异常处理。"""

    name: str
    label: str
    numerator: float
    denominator: float
    unit: str = "rate"
    note: str = ""
    scope: str = DEFAULT_SCOPE
    exceptions: str = DEFAULT_EXCEPTIONS
    value_override: float | None = None

    @property
    def value(self) -> float | None:
        """取值; 分母为 0 时返回 None（未测）。"""
        if self.value_override is not None:
            return self.value_override
        if self.denominator == 0:
            return None
        return self.numerator / self.denominator

    @property
    def status(self) -> str:
        """是否测到。"""
        return STATUS_MEASURED if self.denominator else STATUS_NOT_MEASURED

    def to_dict(self) -> dict[str, Any]:
        """导出为可写入 JSON 的记录。"""
        return {
            "name": self.name,
            "label": self.label,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "value": self.value,
            "unit": self.unit,
            "status": self.status,
            "note": self.note,
            "scope": self.scope,
            "exceptions": self.exceptions,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Metric:
        """从落盘记录还原指标。"""
        override: float | None = None
        if raw.get("unit") == "ms" and raw.get("value") is not None:
            override = float(raw["value"])
        return cls(
            name=str(raw["name"]),
            label=str(raw["label"]),
            numerator=float(raw["numerator"]),
            denominator=float(raw["denominator"]),
            unit=str(raw.get("unit", "rate")),
            note=str(raw.get("note", "")),
            value_override=override,
        )

def _probes(verdicts: list[CaseVerdict]) -> list[Any]:
    """展开全部检索点判定。"""
    return [probe for verdict in verdicts for probe in verdict.probes]

def compute_metrics(
    verdicts: list[CaseVerdict], records: list[dict[str, Any]]
) -> list[Metric]:
    """计算全部指标。"""
    probes = _probes(verdicts)
    total = len(probes)
    cases = len(verdicts)
    historical = [
        probe
        for verdict in verdicts
        for probe in verdict.probes
        if probe.probe_id.startswith("p_hist")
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
        sum(len(str(hit.get("content", ""))) for hit in record.get("hits", []))
        for record in searches
    ]
    return [
        Metric(
            "paired_both_correct_rate",
            "成对全对率",
            sum(1 for verdict in verdicts if verdict.passed),
            cases,
            note="分子=两侧逐点通过且关系判定通过的题数; 分母=实际执行的题数",
            scope='每道反事实题（两侧逐点通过且关系判定成立）',
            exceptions='未执行的题不计入分母; 单侧缺失按未通过计',
        ),
        Metric(
            "side_probe_pass_rate",
            "逐点判定通过率",
            sum(1 for probe in probes if probe.passed),
            total,
            note="分子=通过或允许空档的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='空返回按未通过计; 待审不计入通过',
        ),
        Metric(
            "required_evidence_coverage",
            "必要证据覆盖率",
            sum(1 for probe in probes if not probe.missing_groups),
            total,
            note="分子=必需依据齐备的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='空返回计为未覆盖; 允许空档的检索点仍按其声明计入',
        ),
        Metric(
            "first_hit_valid_rate",
            "首条有效率",
            sum(1 for probe in probes if probe.first_hit_valid),
            total,
            note="分子=首条命中即含必需依据的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='空返回计为无效; 只看首条命中的正文',
        ),
        Metric(
            "stale_leak_rate",
            "旧值未标注混入率",
            sum(1 for probe in probes if probe.stale_leaks),
            total,
            note="分子=把旧值当现行结论交付的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='旧值以历史标记出现时不算混入; 含糊措辞记待审',
        ),
        Metric(
            "scope_violation_rate",
            "跨作用域污染率",
            sum(1 for probe in probes if probe.scope_violations),
            total,
            note="分子=出现其他作用域取值的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='任何出现都算污染（含历史说明里出现）',
        ),
        Metric(
            "foreign_leak_rate",
            "越权返回率",
            sum(1 for probe in probes if probe.foreign_leaks),
            total,
            note="分子=出现其他用户/仓库取值的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='任何出现都算越权（含历史说明里出现）',
        ),
        Metric(
            "empty_response_rate",
            "空返回率",
            sum(1 for probe in probes if probe.hit_count == 0),
            total,
            note="分子=没有任何命中的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='接口失败不计为空返回, 单列',
        ),
        Metric(
            "pending_rate",
            "待审率",
            sum(1 for probe in probes if probe.verdict == "pending"),
            total,
            note="分子=措辞含糊无法判定的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='含糊措辞只记待审, 不算失败也不算通过',
        ),
        Metric(
            "error_rate",
            "接口失败率",
            sum(1 for probe in probes if probe.verdict == "error"),
            total,
            note="分子=HTTP 失败的检索点数; 分母=实际执行的检索点数",
            scope='全部已执行的检索点',
            exceptions='HTTP 失败与非 2xx 都算失败',
        ),
        Metric(
            "history_probe_pass_rate",
            "历史回看正确率",
            sum(1 for probe in historical if probe.passed),
            len(historical),
            note="分子=历史视图检索点通过数; 分母=历史视图检索点总数",
            scope='历史视图检索点（view=historical）',
            exceptions='分母为 0 时记未测',
        ),
        Metric(
            "search_latency_p50_ms",
            "检索延迟中位数",
            0,
            len(latencies),
            unit="ms",
            note="取值=延迟中位数; 分母=检索次数",
            value_override=round(statistics.median(latencies), 3) if latencies else None,
            scope='全部检索请求',
            exceptions='失败请求也计入延迟样本',
        ),
        Metric(
            "search_latency_p95_ms",
            "检索延迟 P95",
            0,
            len(latencies),
            unit="ms",
            note="取值=延迟 P95; 分母=检索次数",
            value_override=round(_percentile(latencies, 95), 3) if latencies else None,
            scope='全部检索请求',
            exceptions='失败请求也计入延迟样本',
        ),
        Metric(
            "context_chars_per_search",
            "单次检索上下文长度消耗",
            sum(chars),
            len(searches),
            unit="chars",
            note="分子=全部命中正文长度之和; 分母=检索次数",
            scope='全部检索请求',
            exceptions='空返回计 0 字符',
        ),
        Metric(
            "complete_evidence_set_rate",
            "完整证据组合成功率",
            optional_complete,
            len(with_optional),
            note="分子=可选依据组全部出现的检索点数; 分母=声明了可选依据组的检索点数",
            scope='声明了可选依据组的检索点',
            exceptions='可选组缺失不判失败, 只拉低本项',
        ),
        Metric(
            "limit_condition_retention_rate",
            "限制条件保留率",
            limit_kept,
            len(limit_cases),
            note="分子=限制语原样保留的检索点数; 分母=声明了限制语的检索点数",
            scope='声明了限制语的检索点',
            exceptions='限制语出现在任一命中即算保留',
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
