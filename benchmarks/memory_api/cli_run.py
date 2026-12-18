"""命令行编排的辅助流程。

包含: 评分器自测、一轮完整回放、可比视图、归档诊断差异与基线对照。
"""

from __future__ import annotations

import json
import secrets
from copy import deepcopy
from pathlib import Path
from typing import Any

from benchmarks.memory_api.compare import compare_runs, verdicts_from_records
from benchmarks.memory_api.diagnostic import judge_controls
from benchmarks.memory_api.gold_models import ProbeGold
from benchmarks.memory_api.judge import CaseVerdict, judge_probe
from benchmarks.memory_api.replay import replay_all, replay_diagnostic
from benchmarks.memory_api.spec import CaseGold, CaseSpec, parse_case_gold


def _probe_gold(raw: dict[str, Any]) -> ProbeGold:
    """从夹具原始字典构造标准答案。"""
    gold = parse_case_gold(
        {
            "case_id": "control",
            "relation": "invariance",
            "left": {"probes": {"p": raw["gold"]}},
            "right": {"probes": {"p": raw["gold"]}},
        },
        "control",
    )
    return gold.left.probes["p"]


def judge_self_test() -> dict[str, Any]:
    """评分器自测: 故意构造的错误响应必须被抓出来。"""
    rows: list[dict[str, Any]] = []
    false_allow = 0
    false_allow_total = 0
    false_reject = 0
    false_reject_total = 0
    for control in judge_controls():
        gold = _probe_gold(control)
        verdict = judge_probe("control", "left", "p", control["hits"], gold)
        rows.append(
            {
                "control_id": control["control_id"],
                "expect": control["expect"],
                "verdict": verdict.verdict,
                "note": control["note"],
                "reasons": list(verdict.reasons),
            }
        )
        if control["expect"] == "fail":
            false_allow_total += 1
            if verdict.passed:
                false_allow += 1
        if control["expect"] == "pass":
            false_reject_total += 1
            if not verdict.passed:
                false_reject += 1
    return {
        "controls": rows,
        "false_allow_numerator": false_allow,
        "false_allow_denominator": false_allow_total,
        "false_allow_rate": (false_allow / false_allow_total) if false_allow_total else None,
        "false_reject_numerator": false_reject,
        "false_reject_denominator": false_reject_total,
        "false_reject_rate": (false_reject / false_reject_total) if false_reject_total else None,
    }


def _run_once(
    cases: list[CaseSpec],
    gold: dict[str, CaseGold],
    workdir: Path,
    feature_env: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[Any], dict[str, int]]:
    """跑一轮完整回放, 返回 (原始记录, 逐题判定, 产品实例里实测的开关档位)。"""
    frozen = deepcopy(cases)
    run = secrets.token_hex(16)
    lefts, rights = replay_all(cases, workdir, feature_env, run_id=run)
    records: list[dict[str, Any]] = []
    for left, right in zip(lefts, rights, strict=True):
        records.extend(left.records)
        records.extend(right.records)
    from benchmarks.memory_api.arms import feature_env as defaults

    policy = {
        k.removeprefix("DMSA_FEATURE_").lower(): int(v)
        for k, v in {**defaults(()), **(feature_env or {})}.items()
    }
    verdicts = verdicts_from_records(
        frozen, gold, records, expected_policy=policy, expected_run=run
    )
    observed = policy if all(s.features == policy for s in lefts + rights) else {}
    return records, verdicts, observed


def _stable_view(records: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """去掉耗时等易变字段后的可比视图。"""
    view = []
    for record in records:
        view.append(
            (
                record.get("case_id"),
                record.get("side"),
                record.get("op"),
                record.get("index"),
                record.get("probe_id"),
                record.get("status_code"),
                record.get("hit_count"),
                record.get("response_digest"),
            )
        )
    return view


def _diagnostic_diff(path: Path, workdir: Path) -> dict[str, Any]:
    """回放归档诊断样例并与归档输出对照。"""
    entries = json.loads(path.read_text(encoding="utf8"))
    items: list[dict[str, Any]] = []
    diff_count = 0
    searches = 0
    for entry in entries:
        result = replay_diagnostic(entry, workdir)
        for record in result.records:
            if record.get("op") != "search":
                continue
            searches += 1
            probe_id = str(record["probe_id"])
            archived: dict[str, Any] = next(
                (item for item in entry["searches"] if item["probe_id"] == probe_id), {}
            )
            archived_contents = [
                str(hit.get("content", "")) for hit in archived.get("archived", [])
            ]
            now_contents = [str(hit.get("content", "")) for hit in record.get("hits", [])]
            same = archived_contents == now_contents
            if not same:
                diff_count += 1
            items.append(
                {
                    "case_id": entry["case_id"],
                    "probe_id": probe_id,
                    "same_as_archive": same,
                    "archived": archived_contents,
                    "current": now_contents,
                    "note": "与归档一致" if same else "与归档不一致（归档是旧实现输出, 不判对错）",
                }
            )
    return {"cases": len(entries), "searches": searches, "diff_count": diff_count, "items": items}


def all_metrics(
    verdicts: list[Any], records: list[dict[str, Any]], findings: list[Any]
) -> list[Any]:
    """全部指标: 基础指标 + 专项指标, 便于逐条记录重算比对。"""
    from benchmarks.memory_api.metrics import compute_metrics
    from benchmarks.memory_api.metrics_extra import (
        duplicate_hit_metric,
        net_new_evidence_metric,
        verbatim_metrics,
    )

    metrics = compute_metrics(verdicts, records)
    metrics += verbatim_metrics(findings)
    metrics.append(duplicate_hit_metric(records))
    metrics.append(net_new_evidence_metric(verdicts))
    return metrics


def _comparison_from_file(
    baseline_path: Path, verdicts: list[Any], records: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    """与既有基线结果对照。"""
    if not baseline_path.exists():
        return None
    payload = json.loads(baseline_path.read_text(encoding="utf8"))
    baseline = [CaseVerdict.from_dict(item) for item in payload.get("cases", [])]
    baseline_records: list[dict[str, Any]] | None = None
    sibling = baseline_path.parent / "records.json"
    if sibling.exists():
        loaded = json.loads(sibling.read_text(encoding="utf8"))
        if isinstance(loaded, list):
            baseline_records = loaded
    if baseline_records:
        declared = payload.get("arm", {}).get("feature_env", {})
        expected = {k.removeprefix("DMSA_FEATURE_").lower(): int(v) for k, v in declared.items()}
        if (
            expected != baseline_records[0].get("policy")
            or payload.get("features_observed") != expected
        ):
            return {"comparable": False, "reason": "基线声明与实际策略不符", "paired_stats": None}
    return compare_runs(baseline, verdicts, baseline_records, records)
