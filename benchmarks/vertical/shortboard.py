"""single-session-preference 短板与默认检索配置的单独报告.

从既有落盘产物只读取数，不重跑模型、不改写旧结果；所有数字都是本地代理
指标，``official_score`` 恒为 null。报告把 hybrid 检索固化为默认检索配置的
配对证据（配对 McNemar p、分题型 R@5 与 e2e）与 ``single-session-preference``
这一最弱题型的短板单独列出。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.final_summary_qwen import qwen_summary
from benchmarks.vertical.shortboard_config import (
    BASELINE_ARM,
    DEFAULT_ARM,
    E2E_KEY,
    FOCUS_TYPE,
    METRIC_SCOPE,
    PREFERENCE_NOTE,
    QA_BASELINE_ARM,
    QA_DEFAULT_ARM,
    R5_KEY,
    SHORTBOARD_PREFERENCE_KEYS,
)
from benchmarks.vertical.shortboard_render import render_markdown
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.shortboard")


def _preference_values(
    metrics: dict[str, Any], question_type: str, arm: str
) -> dict[str, Any]:
    """取某题型某臂的偏好计分；题型缺失时回退 overall，再缺失返回 {}."""
    by_type = (
        metrics.get("by_question_type", {}).get(question_type, {}).get(arm) or {}
    )
    values = by_type.get("preference") or (
        metrics.get("overall", {}).get(arm, {}).get("preference") or {}
    )
    return {
        key: values.get(key) for key in SHORTBOARD_PREFERENCE_KEYS if key in values
    }


def _delta_pp(arm_value: Any, base_value: Any) -> float | None:
    """两值之差的百分点数；任一缺失返回 None，缺失不补零."""
    if arm_value is None or base_value is None:
        return None
    return round((float(arm_value) - float(base_value)) * 100, 1)


def _pair(
    values: dict[str, Any], arm_key: str, base_key: str, metric_key: str
) -> dict[str, Any]:
    """提取同一指标的 baseline/对照值与百分点差."""
    base_value = (values.get(base_key) or {}).get(metric_key)
    arm_value = (values.get(arm_key) or {}).get(metric_key)
    return {
        base_key: base_value,
        arm_key: arm_value,
        "delta_pp": _delta_pp(arm_value, base_value),
    }


def build(
    retrieval: dict[str, Any] | None,
    hybrid_qa: dict[str, Any] | None,
    qa_v2: dict[str, Any],
) -> dict[str, Any]:
    """从检索、hybrid 问答与 qa_v2 三份产物构建短板报告."""
    qwen = qwen_summary(retrieval, hybrid_qa, qa_v2)
    if not qwen:
        raise ValueError("shortboard: 没有可用的检索或问答结果")

    retrieval_pair = _pair(
        qwen.get("retrieval", {}), DEFAULT_ARM, BASELINE_ARM, R5_KEY
    )
    hybrid_e2e = (qwen.get("hybrid_qa") or {}).get(E2E_KEY)
    sparse_e2e = (qwen.get("sparse_qa") or {}).get(E2E_KEY)
    if sparse_e2e is None:
        sparse_e2e = (
            qa_v2.get("metrics", {}).get("overall", {}).get(QA_BASELINE_ARM) or {}
        ).get(E2E_KEY)
    qa_pair = {
        QA_BASELINE_ARM: sparse_e2e,
        QA_DEFAULT_ARM: hybrid_e2e,
        "delta_pp": _delta_pp(hybrid_e2e, sparse_e2e),
    }
    mcnemar = qwen.get("hybrid_vs_sparse_mcnemar") or {}

    per_type_r5: dict[str, Any] = {}
    for question_type, arms in qwen.get("retrieval_by_type_r5", {}).items():
        base_value = arms.get(BASELINE_ARM)
        arm_value = arms.get(DEFAULT_ARM)
        per_type_r5[question_type] = {
            BASELINE_ARM: base_value,
            DEFAULT_ARM: arm_value,
            "delta_pp": _delta_pp(arm_value, base_value),
        }
    per_type_e2e: dict[str, Any] = {}
    for question_type, entry in qwen.get("qa_by_question_type", {}).items():
        per_type_e2e[question_type] = _pair(
            entry, QA_DEFAULT_ARM, QA_BASELINE_ARM, E2E_KEY
        )
    per_type_p: dict[str, Any] = {}
    for question_type, test in qwen.get("qa_significance_by_type", {}).items():
        per_type_p[question_type] = {
            key: test.get(key)
            for key in (
                "paired_cases",
                "base_only_success",
                "arm_only_success",
                "mcnemar_p_exact_two_sided",
            )
        }

    focus_r5 = per_type_r5.get(FOCUS_TYPE, {})
    focus_e2e = per_type_e2e.get(FOCUS_TYPE, {})
    focus_p = per_type_p.get(FOCUS_TYPE, {})
    best_r5 = _max_value(per_type_r5, DEFAULT_ARM)
    best_e2e = _max_value(per_type_e2e, QA_DEFAULT_ARM)

    run = ((hybrid_qa or {}).get("runs") or [{}])[0]
    hybrid_metrics = run.get("metrics", {})
    hybrid_arm = next(iter(hybrid_metrics.get("overall", {})), QA_DEFAULT_ARM)
    preference = {
        QA_BASELINE_ARM: _preference_values(
            qa_v2.get("metrics", {}), FOCUS_TYPE, QA_BASELINE_ARM
        ),
        QA_DEFAULT_ARM: _preference_values(
            hybrid_metrics, FOCUS_TYPE, hybrid_arm
        ),
    }
    preference = {key: value for key, value in preference.items() if value}

    return {
        "official_score": None,
        "metric_scope": METRIC_SCOPE,
        "default_retrieval_config": {
            "arm": DEFAULT_ARM,
            "baseline": f"{BASELINE_ARM}（同库 dense_weight=0 配对消融）",
            "scope": "LongMemEval-S 500 题配对证据；只覆盖本语料，不外推",
            "retrieval_r5": retrieval_pair,
            E2E_KEY: qa_pair,
            "paired_mcnemar_p": mcnemar.get("mcnemar_p_exact_two_sided"),
            "paired_counts": {
                key: mcnemar.get(key)
                for key in (
                    "paired_cases",
                    "both_success",
                    "base_only_success",
                    "arm_only_success",
                    "both_fail",
                )
                if key in mcnemar
            },
        },
        "per_type_retrieval_r5": per_type_r5,
        "per_type_end_to_end_accuracy": per_type_e2e,
        "per_type_paired_mcnemar": per_type_p,
        "shortboard": {
            "question_type": FOCUS_TYPE,
            "status": "present" if (focus_r5 or focus_e2e) else "missing_in_inputs",
            "retrieval_r5": focus_r5,
            E2E_KEY: focus_e2e,
            "paired_mcnemar_p": focus_p.get("mcnemar_p_exact_two_sided"),
            "r5_gap_to_best_type_pp": _delta_pp(best_r5, focus_r5.get(DEFAULT_ARM)),
            "e2e_gap_to_best_type_pp": _delta_pp(
                best_e2e, focus_e2e.get(QA_DEFAULT_ARM)
            ),
            "preference": preference,
            "note": PREFERENCE_NOTE,
        },
        "inputs": {
            "retrieval_embedder": qwen.get("embedder"),
            "retrieval_tasks": (retrieval or {}).get("run_metadata", {}).get(
                "record_count"
            ),
            "hybrid_qa_run": qwen.get("run_metadata"),
            "qa_v2_rows": len(qa_v2.get("rows", [])),
        },
    }


def _max_value(table: dict[str, Any], key: str) -> float | None:
    """取分题型表中某字段的最大值；全缺失返回 None."""
    values = [
        float(entry[key])
        for entry in table.values()
        if entry.get(key) is not None
    ]
    return max(values) if values else None


def main() -> int:
    """读取三份既有产物，生成短板报告 JSON 与 Markdown."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--retrieval",
        default="benchmarks/results/vertical-longmemeval-hybrid-qwen3-tei.json",
    )
    parser.add_argument(
        "--hybrid-qa",
        default="benchmarks/results/vertical-qwen3-tei-hybrid-qa-4b-emb.json",
    )
    parser.add_argument(
        "--qa-v2", default="benchmarks/results/vertical-longmemeval-qa-v2.json"
    )
    parser.add_argument(
        "--output",
        default=(
            "benchmarks/results/vertical-single-session-preference-shortboard-1208.json"
        ),
    )
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    retrieval = json.loads(Path(args.retrieval).read_text(encoding="utf-8"))
    hybrid_qa = json.loads(Path(args.hybrid_qa).read_text(encoding="utf-8"))
    qa_v2 = json.loads(Path(args.qa_v2).read_text(encoding="utf-8"))
    report = build(retrieval, hybrid_qa, qa_v2)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    output.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    _logger.info("shortboard wrote results", json=str(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
