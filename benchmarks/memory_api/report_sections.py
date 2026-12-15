"""报告的各段落渲染。

拆成独立模块, 让 :mod:`benchmarks.memory_api.report` 只负责落盘与编排。
每个段落都是纯函数: 输入结果字典, 输出 Markdown 行。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from benchmarks.memory_api.metrics import Metric
from benchmarks.memory_api.verdicts import CaseVerdict


def feature_lines(payload: dict[str, Any]) -> list[str]:
    """产品实例里实测到的开关档位（证明开关真的打开）。"""
    features = payload.get("features_observed") or {}
    if not features:
        return []
    active = [name for name, level in features.items() if level]
    return [f"- 产品实例实测开关: {features} → 生效: {active or '无（全关）'}"]

def metric_table(metrics: Sequence[Metric | dict[str, Any]]) -> list[str]:
    """指标表格。非比率型指标只显示取值与样本数。"""
    lines = [
        "| 指标 | 分子 | 分母 | 取值 | 适用范围 | 异常处理 |",
        "| --- | ---: | ---: | ---: | --- | --- |",
    ]
    for raw in metrics:
        metric = raw if isinstance(raw, Metric) else Metric.from_dict(raw)
        if metric.unit == "ms":
            numerator = "—"
            value = f"{metric.value:g} ms"
        else:
            numerator = f"{metric.numerator:g}"
            value = f"{metric.value:g}" if metric.value is not None else "未测"
        lines.append(
            f"| {metric.label} | {numerator} | {metric.denominator:g} | {value} | "
            f"{metric.scope} | {metric.exceptions} |"
        )
    return lines

def case_table(verdicts: Sequence[CaseVerdict | dict[str, Any]]) -> list[str]:
    """逐题结果表格。"""
    lines = [
        "| 题号 | 关系 | 结果 | 理由 |",
        "| --- | --- | --- | --- |",
    ]
    for raw in verdicts:
        verdict = raw if isinstance(raw, CaseVerdict) else CaseVerdict.from_dict(raw)
        reason = "; ".join(verdict.reasons[:4])
        if len(verdict.reasons) > 4:
            reason += f"; …共 {len(verdict.reasons)} 条"
        lines.append(
            f"| {verdict.case_id} | {verdict.relation} | "
            f"{'通过' if verdict.passed else '未通过'} | {reason} |"
        )
    return lines

def probe_lines(verdicts: Sequence[CaseVerdict | dict[str, Any]]) -> list[str]:
    """未通过检索点的明细。"""
    lines: list[str] = []
    for raw in verdicts:
        verdict = raw if isinstance(raw, CaseVerdict) else CaseVerdict.from_dict(raw)
        for probe in verdict.probes:
            if probe.passed:
                continue
            lines.append(
                f"- `{verdict.case_id}` / {probe.side} / {probe.probe_id}: "
                f"**{probe.verdict}** — {'; '.join(probe.reasons[:5])}"
            )
            if probe.text:
                lines.append(f"  - 返回正文: `{probe.text.replace(chr(10), ' ⏎ ')[:400]}`")
    if not lines:
        lines.append("- 全部检索点通过。")
    return lines

def header(payload: dict[str, Any]) -> list[str]:
    """报告头部: 实验组、源码版本、基线性质、环境、输入摘要与评分器版本。"""
    source = payload.get("baseline_freeze", {}).get("source", {})
    runtime = payload.get("baseline_freeze", {}).get("runtime", {})
    inputs = payload.get("baseline_freeze", {}).get("inputs", {})
    arm = payload.get("arm", {})
    return [
        f"# 反事实评测报告 · {arm.get('label', arm.get('name', 'unknown'))}",
        "",
        f"- 实验组: `{arm.get('name')}` — {arm.get('description', '')}",
        f"- 可用性: {'可用' if arm.get('available') else '未接入'} "
        f"{arm.get('unavailable_reason', '')}",
        f"- 源码版本: `{source.get('revision')}` （分支 `{source.get('branch')}`）",
        f"- 基线性质: {source.get('baseline_kind')} "
        f"（未跟踪源码文件 {source.get('untracked_source_count', 0)} 个, "
        f"源码摘要 `{str(source.get('source_digest', {}).get('digest', ''))[:16]}`）",
        f"- 工作副本: {'**含未提交改动**' if source.get('worktree_dirty') else '干净'} "
        f"— {source.get('integrity_note', '')}",
        f"- 运行环境: Python {runtime.get('python')} / {runtime.get('platform')} / "
        f"SQLite {runtime.get('sqlite')}",
        f"- 输入摘要: `{inputs.get('cases_digest', '')[:16]}`（{inputs.get('cases_lines')} 题）, "
        f"答案摘要 `{inputs.get('gold_digest', '')[:16]}`",
        f"- 评分器版本: `{inputs.get('scorer_version')}`",
        *feature_lines(payload),
    ]

def self_test_section(payload: dict[str, Any]) -> list[str]:
    """评分器自测段落。"""
    self_test = payload.get("judge_self_test")
    if not self_test:
        return []
    lines = ["", "## 评分器自测（与被测系统表现分开）", ""]
    for item in self_test.get("controls", []):
        lines.append(
            f"- `{item['control_id']}`: 期望 {item['expect']} / 实得 {item['verdict']} "
            f"— {item['note']}"
        )
    lines.append(
        f"- 错误答案误放行率: {self_test.get('false_allow_rate')} "
        f"（{self_test.get('false_allow_numerator')}/{self_test.get('false_allow_denominator')}）"
    )
    lines.append(
        f"- 错拒率: {self_test.get('false_reject_rate')} "
        f"（{self_test.get('false_reject_numerator')}/{self_test.get('false_reject_denominator')}）"
    )
    return lines

def directions_section(payload: dict[str, Any]) -> list[str]:
    """各创新方向的独立结果（基线现状, 不是收益）。"""
    directions = payload.get("directions")
    if not directions:
        return []
    lines = [
        "",
        "## 各创新方向的独立结果（基线现状, 非收益）",
        "",
        "| 方向 | 题数 | 检索点 | 通过 | 通过率 | 主要缺陷 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in directions:
        rate = item.get("pass_rate")
        defects = "; ".join(
            f"{key}×{value}" for key, value in sorted(item.get("defects", {}).items())
        )
        lines.append(
            f"| {item.get('direction')} | {item.get('cases')} | {item.get('probes')} | "
            f"{item.get('passed')} | {'未测' if rate is None else f'{rate:.4f}'} | "
            f"{defects or '—'} |"
        )
    return lines

def arms_section(payload: dict[str, Any]) -> list[str]:
    """实验组总表。"""
    arms = payload.get("arms")
    if not arms:
        return []
    lines = [
        "",
        "## 实验组总表",
        "",
        "| 实验组 | 生效开关 | 成对全对 | 改对 | 改错 | 新缺陷 | 响应变化 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in arms:
        lines.append(
            f"| {row.get('arm')} | {row.get('features') or '—'} | {row.get('paired')} | "
            f"{row.get('fixed')} | {row.get('broken')} | {row.get('new_defects')} | "
            f"{row.get('changed')} |"
        )
    return lines

def comparison_section(payload: dict[str, Any]) -> list[str]:
    """与基线对照段落。"""
    comparison = payload.get("comparison")
    if not comparison:
        return []
    lines = ["", "## 与基线对照", ""]
    lines.append(f"- 改对: {comparison.get('fixed')}")
    lines.append(f"- 改错（由对变错）: {comparison.get('broken')}")
    lines.append(f"- 两者均正确: {comparison.get('both_correct')}")
    lines.append(f"- 两者均错误: {comparison.get('both_wrong')}")
    lines.append(f"- 待审或接口失败: {comparison.get('pending_or_error')}")
    lines.append(f"- 独立新缺陷数量: {comparison.get('new_defect_count')}")
    stats = comparison.get("paired_stats")
    if stats:
        interval = stats.get("confidence_interval", {})
        lines.append(
            f"- 配对统计: 改对 {stats.get('fixed')} / 改错 {stats.get('broken')} / "
            f"不一致题对 {stats.get('discordant')}; "
            f"成对全对率差值 {stats.get('paired_both_correct_delta')} "
            f"(区间 [{interval.get('low')}, {interval.get('high')}], "
            f"自助 {interval.get('iterations')} 次, 种子 {interval.get('seed')})"
        )
        lines.append(f"- 显著性: {stats.get('significance')}")
        lines.append(f"- 结论: {stats.get('conclusion')}")
    change = comparison.get("response_change")
    if change:
        lines.append(
            f"- 返回结果变化: {change.get('changed_probes')}/"
            f"{change.get('compared_probes')} 个检索点; {change.get('conclusion')}"
        )
    for regression in comparison.get("regressions", []):
        lines.append(
            f"- 退化: `{regression['case_id']}` {regression['side']}/{regression['probe_id']}: "
            f"{'; '.join(regression['reasons'][:3])}"
        )
    return lines

def repeat_section(payload: dict[str, Any]) -> list[str]:
    """重复运行一致性段落。"""
    repeat = payload.get("repeat_check")
    if not repeat:
        return []
    lines = ["", "## 重复运行一致性", ""]
    lines.append(f"- 结论: {repeat.get('summary')}")
    for difference in repeat.get("differences", [])[:10]:
        lines.append(f"- 差异: {difference}")
    return lines

def diagnostic_section(payload: dict[str, Any]) -> list[str]:
    """归档诊断样例差异段落。"""
    diagnostic = payload.get("diagnostic_diff")
    if not diagnostic:
        return []
    lines = ["", "## 归档诊断样例差异（归档 actual 不是标准答案）", ""]
    lines.append(
        f"- 组数: {diagnostic.get('cases')}, 检索次数: {diagnostic.get('searches')}, "
        f"与归档不一致: {diagnostic.get('diff_count')}"
    )
    for item in diagnostic.get("items", [])[:20]:
        lines.append(f"- `{item['case_id']}` / {item['probe_id']}: {item['note']}")
    return lines

def caveats_section(payload: dict[str, Any]) -> list[str]:
    """口径与未测项段落。"""
    caveats = payload.get("caveats", [])
    if not caveats:
        return []
    lines = ["", "## 口径与未测项", ""]
    for caveat in caveats:
        lines.append(f"- {caveat}")
    return lines

__all__ = [
    "arms_section",
    "case_table",
    "caveats_section",
    "comparison_section",
    "diagnostic_section",
    "directions_section",
    "header",
    "metric_table",
    "probe_lines",
    "repeat_section",
    "self_test_section",
]
