"""反事实题库构造。

题库分两层落盘: ``cases.jsonl`` 只含请求（回放器唯一能看到的文件）,
``gold.jsonl`` 只含标准答案（只有评分器读）。每道题由左右两侧组成, 两侧
之间只允许一个因素变化, 构造时用 :func:`benchmarks.memory_api.factors.single_factor`
机械核对, 不满足的题不允许进入题库。

每道题还标注 ``directions``: 它针对哪些创新方向（01–05）, 供按方向汇总结果。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.memory_api.corpus_cases import (
    _duplicate_relay,
    _gap_then_support,
    _history_view,
    _move_destination,
    _move_paraphrase,
    _policy_amount,
    _preference_order,
    _user_isolation,
    _weekday_correction,
)
from benchmarks.memory_api.corpus_cases_directions import (
    _recheck_net_new,
    _recheck_scope,
    _sets_budget,
    _sets_complementary,
    _sets_duplicate,
    _sets_negation,
)
from benchmarks.memory_api.corpus_cases_spans import (
    _scope_exception_window,
    _span_boundary,
    _span_denied,
    _span_long_message,
    _span_repeat,
    _state_dependent_chain,
    _state_validity_gate,
)
from benchmarks.memory_api.corpus_cases_triggers import (
    _recheck_conflict,
    _sets_crowded_budget,
)
from benchmarks.memory_api.corpus_confirmation import all_confirmation_cases
from benchmarks.memory_api.corpus_confirmation_extra import all_extra_cases
from benchmarks.memory_api.diagnostic import build_diagnostic, judge_controls
from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.factors import single_factor
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
DATA_DIR = Path(__file__).resolve().parent / "data"


def all_cases() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """全部反事实题。"""
    return [
        _move_paraphrase(),
        _move_destination(),
        _history_view(),
        _preference_order(),
        _user_isolation(),
        _gap_then_support(),
        _policy_amount(),
        _weekday_correction(),
        _duplicate_relay(),
        _recheck_net_new(),
        _recheck_scope(),
        _sets_complementary(),
        _sets_duplicate(),
        _sets_negation(),
        _sets_budget(),
        _span_long_message(),
        _span_repeat(),
        _span_denied(),
        _span_boundary(),
        _scope_exception_window(),
        _state_dependent_chain(),
        _state_validity_gate(),
        _recheck_conflict(),
        _sets_crowded_budget(),
    ]


def write_corpus(output_dir: Path) -> dict[str, int]:
    """生成题库、答案、诊断集与评分器对照夹具。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    cases: list[dict[str, Any]] = []
    golds: list[dict[str, Any]] = []
    for case, gold in all_cases():
        check = single_factor(case["left"], case["right"])
        if not check["single"]:
            raise MemoryApiCaseError(f"{case['case_id']} is not a single-factor pair: {check}")
        cases.append(case)
        golds.append(gold)
    (output_dir / "cases.jsonl").write_text(
        "\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + "\n", encoding="utf8"
    )
    (output_dir / "gold.jsonl").write_text(
        "\n".join(json.dumps(gold, ensure_ascii=False) for gold in golds) + "\n", encoding="utf8"
    )
    confirmation: list[dict[str, Any]] = []
    confirmation_golds: list[dict[str, Any]] = []
    for case, gold in all_confirmation_cases():
        check = single_factor(case["left"], case["right"])
        if not check["single"]:
            raise MemoryApiCaseError(f"{case['case_id']} is not a single-factor pair: {check}")
        confirmation.append(case)
        confirmation_golds.append(gold)
    (output_dir / "confirmation_cases.jsonl").write_text(
        "\n".join(json.dumps(case, ensure_ascii=False) for case in confirmation) + "\n",
        encoding="utf8",
    )
    (output_dir / "confirmation_gold.jsonl").write_text(
        "\n".join(json.dumps(gold, ensure_ascii=False) for gold in confirmation_golds) + "\n",
        encoding="utf8",
    )
    extra: list[dict[str, Any]] = []
    extra_golds: list[dict[str, Any]] = []
    for case, gold in all_extra_cases():
        check = single_factor(case["left"], case["right"])
        if not check["single"]:
            raise MemoryApiCaseError(f"{case['case_id']} is not a single-factor pair: {check}")
        extra.append(case)
        extra_golds.append(gold)
    (output_dir / "confirmation_extra_cases.jsonl").write_text(
        "\n".join(json.dumps(case, ensure_ascii=False) for case in extra) + "\n",
        encoding="utf8",
    )
    (output_dir / "confirmation_extra_gold.jsonl").write_text(
        "\n".join(json.dumps(gold, ensure_ascii=False) for gold in extra_golds) + "\n",
        encoding="utf8",
    )
    diagnostic = build_diagnostic()
    (output_dir / "diagnostic.json").write_text(
        json.dumps(diagnostic, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    controls = judge_controls()
    (output_dir / "judge_controls.json").write_text(
        json.dumps(controls, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    summary = {
        "cases": len(cases),
        "gold": len(golds),
        "confirmation_cases": len(confirmation),
        "diagnostic_cases": len(diagnostic),
        "diagnostic_searches": sum(len(entry["searches"]) for entry in diagnostic),
        "judge_controls": len(controls),
    }
    LOG.info("corpus written", output_dir=str(output_dir), **summary)
    return summary


if __name__ == "__main__":
    write_corpus(DATA_DIR)
