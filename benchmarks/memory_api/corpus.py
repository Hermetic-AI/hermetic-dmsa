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


def _revised_pairs() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """独立审题的两道替换题和独立借阅族。组内是等值写法。"""
    from benchmarks.memory_api.corpus_build import (
        _add,
        _case,
        _gold_probe,
        _probe_gold,
        _search,
        _side,
    )

    def side(texts: list[str], query: str) -> dict[str, Any]:
        return _side([_add(str(i), t) for i, t in enumerate(texts)], [_search("p", query, top_k=3)])

    def gold(groups: list[list[str]], forbidden: list[str]) -> dict[str, Any]:
        return _probe_gold({"p": _gold_probe(groups, forbidden_current=forbidden)})

    def amounts(label: str, n: int) -> list[str]:
        return [f"{label}{n}元", f"{label}{n} yuan"]

    defaults = ["国内住宿默认500元。", "北京四月住宿650元。"]
    question = "国内住宿默认金额和北京四月住宿金额分别是多少？"
    both = gold(
        [amounts("国内住宿默认", 500), amounts("北京四月住宿", 650)],
        ["800元", "800 yuan", *amounts("国内住宿默认", 650), *amounts("北京四月住宿", 500)],
    )
    rule = ["北京四月住宿标准：普通出差650元，培训500元。"]
    period = "普通读者的纸质图书借阅期是多久？"
    return [
        _case(
            "cf-sets-crowded-budget-v2-noise",
            "sets",
            "invariance",
            "只变发票结算日",
            side([*defaults, "发票周一结算。"], question),
            side([*defaults, "发票周二结算。"], question),
            both,
            both,
            ["03"],
        ),
        _case(
            "cf-sets-crowded-budget-v2-scope",
            "sets",
            "change",
            "只变所问出差类型",
            side(rule, "北京四月普通出差住宿标准？"),
            side(rule, "北京四月培训住宿标准？"),
            gold([amounts("普通出差", 650)], amounts("普通出差", 500)),
            gold([amounts("培训", 500)], amounts("培训", 650)),
            ["01", "03"],
        ),
        _case(
            "cf-loan-duration-v2",
            "loan-duration",
            "change",
            "只变借阅期",
            side(["普通读者的纸质图书借阅期为14天。"], period),
            side(["普通读者的纸质图书借阅期为21天。"], period),
            gold([["14天", "14 days"]], ["21天", "21 days"]),
            gold([["21天", "21 days"]], ["14天", "14 days"]),
            ["01"],
        ),
    ]


def write_v2(output_dir: Path) -> None:
    """只向新目录写入修订开发集和单独的新题族，绝不覆盖旧文件。"""
    output_dir.mkdir(parents=True, exist_ok=False)
    pairs = _revised_pairs()
    dev = [pair for pair in all_cases() if pair[0]["case_id"] != "cf-sets-crowded-budget"]
    for prefix, items in (("dev", dev + pairs[:2]), ("loan", pairs[2:])):
        for case, _ in items:
            if not single_factor(case["left"], case["right"])["single"]:
                raise MemoryApiCaseError(case["case_id"])
        for idx, name in enumerate(("cases", "gold")):
            with (output_dir / f"{prefix}_{name}.jsonl").open(
                "x", encoding="utf8", newline="\n"
            ) as f:
                for pair in items:
                    f.write(json.dumps(pair[idx], ensure_ascii=False) + "\n")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--v2", type=Path)
    args = parser.parse_args()
    if args.v2:
        write_v2(args.v2)
    else:
        write_corpus(DATA_DIR)
