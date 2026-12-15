"""专项指标与按方向汇总。

这里放四类指标:

* 原文可核验性与字符区间准确率（方向 04）;
* 重复来源返回率（方向 02/03）;
* 补查净增证据率（方向 02 的黑盒代理指标）;
* 按创新方向分组的通过率与缺陷分布（01–05）。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from benchmarks.memory_api.metrics import Metric
from benchmarks.memory_api.verbatim import SpanFinding
from benchmarks.memory_api.verdicts import CaseVerdict


def verbatim_metrics(findings: list[SpanFinding]) -> list[Metric]:
    """原文可核验率与字符区间准确率。"""
    total = len(findings)
    verbatim = sum(1 for finding in findings if finding.verbatim)
    checked = [finding for finding in findings if finding.range_checked]
    accurate = sum(1 for finding in checked if finding.range_ok)
    return [
        Metric(
            "verbatim_source_rate",
            "原文可核验率",
            verbatim,
            total,
            note="分子=正文逐字存在于本侧写入原文的命中数; 分母=全部命中数",
            scope="全部返回命中",
            exceptions="正文为空或来源头无法剥离时不计入分子",
        ),
        Metric(
            "source_span_accuracy_rate",
            "字符区间准确率",
            accurate,
            len(checked),
            note="分子=区间确实指向该正文的命中数; 分母=带字符区间且可判定的命中数",
            scope="带字符区间且原文为 ASCII 的命中",
            exceptions="非 ASCII 区间口径可能是字节, 不计入分母",
        ),
    ]


def duplicate_hit_metric(records: list[dict[str, Any]]) -> Metric:
    """重复来源返回率: 同一次检索里出现内容完全相同的命中。"""
    searches = [record for record in records if record.get("op") == "search"]
    duplicated = 0
    for record in searches:
        contents = [str(hit.get("content", "")) for hit in record.get("hits", [])]
        duplicated += len(contents) - len(set(contents))
    return Metric(
        "duplicate_hit_rate",
        "重复来源返回率",
        duplicated,
        len(searches),
        note="分子=同一次检索中内容重复的命中条数; 分母=检索次数",
        scope="全部检索次数",
        exceptions="空返回计 0 条重复",
    )


def net_new_evidence_metric(verdicts: list[CaseVerdict]) -> Metric:
    """补查净增证据率: 必要证据不在首条、却在结果里找到。"""
    probes = [probe for verdict in verdicts for probe in verdict.probes]
    passed = [probe for probe in probes if probe.passed]
    net_new = sum(1 for probe in passed if not probe.first_hit_valid)
    return Metric(
        "net_new_evidence_rate",
        "补查净增证据率",
        net_new,
        len(passed),
        note="分子=通过但首条不含必需依据的检索点数; 分母=通过的检索点数",
        scope="通过的检索点",
        exceptions="首条即含必需依据的不计入分子",
    )


def direction_summary(
    cases: list[Any], verdicts: list[CaseVerdict]
) -> list[dict[str, Any]]:
    """按创新方向汇总: 题数、逐点通过率与缺陷分布。"""
    by_case = {verdict.case_id: verdict for verdict in verdicts}
    buckets: dict[str, dict[str, Any]] = {}
    for case in cases:
        verdict = by_case.get(case.case_id)
        if verdict is None:
            continue
        for direction in case.directions:
            bucket = buckets.setdefault(
                direction,
                {"cases": 0, "probes": 0, "passed": 0, "defects": Counter()},
            )
            bucket["cases"] += 1
            for probe in verdict.probes:
                bucket["probes"] += 1
                if probe.passed:
                    bucket["passed"] += 1
                else:
                    for reason in probe.reasons:
                        bucket["defects"][reason.split(":")[0]] += 1
    summary: list[dict[str, Any]] = []
    for direction, bucket in sorted(buckets.items()):
        probes = bucket["probes"]
        summary.append(
            {
                "direction": direction,
                "cases": bucket["cases"],
                "probes": probes,
                "passed": bucket["passed"],
                "pass_rate": (bucket["passed"] / probes) if probes else None,
                "defects": dict(bucket["defects"]),
            }
        )
    return summary


__all__ = [
    "direction_summary",
    "duplicate_hit_metric",
    "net_new_evidence_metric",
    "verbatim_metrics",
]
