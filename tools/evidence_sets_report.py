r"""03 完整证据组合的可复算指标报告.

用法(在项目根执行):

    .venv\Scripts\python.exe tools\evidence_sets_report.py

输出各预算点下四条对照臂的完整组覆盖、重复、错误混拼、无返回、最终长度与耗时。
只统计当前路径能测到的量, 不推断外部任务成功率。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from dmsa.memory.kernel.evidence_baseline import (  # noqa: E402
    covered_facets,
    dedup_baseline,
    diversity_baseline,
    ranked_baseline,
)
from dmsa.memory.kernel.evidence_models import EvidenceBudget  # noqa: E402
from dmsa.memory.kernel.evidence_sets import select_sets  # noqa: E402
from dmsa.memory.kernel.evidence_shadow import SHADOW_ON, run_shadow  # noqa: E402
from tests.evidence_set_samples import SPECS, sample  # noqa: E402

REQUIRED = frozenset({"scope", "amount"})
BUDGETS = (35, 60, 80, 100, 200, 4000)
FIXTURES = (
    ROOT / "docs" / "note" / "1214创新方向" / "design" / "proposal-fixtures.json"
)


def _arms(budget: EvidenceBudget) -> dict[str, tuple[frozenset[str], int, bool, int, int, float]]:
    """跑四条臂, 返回 (覆盖, 重复, 无返回, 字符, token, 毫秒)."""
    candidates = sample()
    facets = {candidate.id: candidate.facets for candidate in candidates}
    result: dict[str, tuple[frozenset[str], int, bool, int, int, float]] = {}
    for name, call in (
        ("ranked", ranked_baseline),
        ("dedup", dedup_baseline),
        ("diversity", diversity_baseline),
    ):
        started = time.perf_counter()
        baseline = call(candidates, budget)
        elapsed = (time.perf_counter() - started) * 1000
        covered = covered_facets(baseline.selected, facets, REQUIRED)
        repeated = len(baseline.selected) - len(set(baseline.selected))
        result[name] = (
            covered,
            repeated,
            not baseline.selected,
            baseline.chars,
            baseline.tokens,
            elapsed,
        )
    started = time.perf_counter()
    plan = select_sets(candidates, specs=SPECS, budget=budget)
    elapsed = (time.perf_counter() - started) * 1000
    repeated = len(plan.order) - len(set(plan.order))
    result["combination"] = (
        plan.covered_facets,
        repeated,
        not plan.order,
        plan.total_chars,
        plan.total_tokens,
        elapsed,
    )
    return result


def _shadow_rows() -> list[tuple[str, str, str, str, str]]:
    """回放固定夹具的影子判定, 返回 (情形, 判定, 会多出, 会少掉, 原因)."""
    import json

    from dmsa.memory.kernel.evidence_models import EvidenceCandidate

    payload = json.loads(FIXTURES.read_text(encoding="utf-8"))
    case = next(item for item in payload["cases"] if item.get("direction") == "03")
    records = case["model_input"]["candidates"]
    candidates = [
        EvidenceCandidate(
            id=str(record["id"]),
            text=str(record["text"]),
            source=str(record.get("root", "")),
        )
        for record in records
    ]
    rows: list[tuple[str, str, str, str, str]] = []
    for check in case["checks"]:
        record = run_shadow(
            check["mock"],
            candidates=candidates,
            formal_order=(),
            formal_text="",
            submitted_revision=check["submitted_revision"],
            current_revision=check["current_revision"],
            mode=SHADOW_ON,
            case=str(check["case"]),
        )
        rows.append(
            (
                str(check["case"]),
                record.verdict,
                ",".join(record.would_add) or "-",
                ",".join(record.would_drop) or "-",
                "; ".join(record.reasons) or "-",
            )
        )
    return rows


def main() -> int:
    """打印对照表."""
    print("字符预算 | 臂 | 交付 | 必需子问题覆盖 | 重复 | 无返回 | 字符 | token | 毫秒")
    print("--- | --- | --- | --- | --- | --- | --- | --- | ---")
    for char_budget in BUDGETS:
        budget = EvidenceBudget(char_budget=char_budget, token_budget=1000, max_items=20)
        for name, (covered, repeated, empty, chars, tokens, elapsed) in _arms(budget).items():
            delivery = "空" if empty else str(len(covered))
            print(
                f"{char_budget} | {name} | {delivery} | {len(covered)}/{len(REQUIRED)} | "
                f"{repeated} | {'是' if empty else '否'} | {chars} | {tokens} | {elapsed:.2f}"
            )
    print()
    print("影子回放 | 判定 | 会多出 | 会少掉 | 原因")
    print("--- | --- | --- | --- | ---")
    for row in _shadow_rows():
        print(" | ".join(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
