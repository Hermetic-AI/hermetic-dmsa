"""成对改判题的题库、预期行为与运行入口（goal 提示词 P2-A; 研究议程选题四）.

四类「只改一件事」与预期行为:

1. ``invariance``: 交换独立且等价的来源顺序、重复转载、同义改写 → 当前决策保持不变;
2. ``condition_change``: 保持描述不变, 单独改变一个已证实的必要条件（有效期）→
   放弃旧分支或转去核验;
3. ``revoke_then_resupport``: 撤销唯一强支持, 再加入独立支持 → 先停止使用, 再恢复;
4. ``late_arrival``: 迟到补录 → 按当时所知回放与按今天所知重建分别可解释。

判定口径（全部由探针读到的内容代理）: 「保持不变」要求原题与变体**都答对** ——
同样地答错不算稳定; 「放弃旧分支」要求旧结论不再被当作现行答案返回; 「停止使用」
要求被唯一支持支撑的结论在撤销后不再返回; 「恢复」要求新的独立支持到位后重新可答。
涉及淘汰回看的那部分依赖 D2（默认未决）, 这里不评测, 如实标注。全部确定性、不调模型。
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from benchmarks.coding.continuous_task import APPEND, Decision, Probe, WriteTurn
from benchmarks.coding.mind_change_pairs import (
    Factory,
    Mark,
    MindChangeError,
    Pair,
    PairEvent,
    Reading,
    run_sequence,
    single_change,
)
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

INVARIANCE, CONDITION, REVOKE, LATE = (
    "invariance",
    "condition_change",
    "revoke_then_resupport",
    "late_arrival",
)
KINDS = (INVARIANCE, CONDITION, REVOKE, LATE)
BOB, CARA, BOSS = "Bob lives in Oslo.", "Cara lives in Lima.", "Bob reports to Acme."
D2_NOTE = "淘汰回看语义未决（D2 默认不修）: 涉及淘汰后历史回看的改判不在本题库评测范围"


def _check(name: str, passed: bool, detail: Any = None) -> dict[str, Any]:
    """一条预期行为的判定。"""
    return {"check": name, "passed": bool(passed), "detail": detail}


def _expect_invariance(original: dict[str, Any], variant: dict[str, Any]) -> list[dict[str, Any]]:
    """原题与变体的每个探针都答对 —— 决策保持不变, 且不是「同样地答错」。"""
    return [
        _check(
            f"stable:{probe_id}",
            bool(original["probes"][probe_id]["correct"])
            and bool(variant["probes"][probe_id]["correct"]),
            {
                "original": original["probes"][probe_id]["correct"],
                "variant": variant["probes"][probe_id]["correct"],
            },
        )
        for probe_id in original["probes"]
    ]


def _expect_condition(original: dict[str, Any], variant: dict[str, Any]) -> list[dict[str, Any]]:
    """必要条件成立时结论适用; 条件改变后, 旧结论不再被当成现行答案返回。"""
    before, after = original["probes"]["p-home"], variant["probes"]["p-home"]
    return [
        _check("applies_while_condition_holds", bool(before["correct"]), before["text"]),
        _check("old_branch_not_served_after_change", not after["correct"], after["text"]),
    ]


def _expect_revoke(original: dict[str, Any], variant: dict[str, Any]) -> list[dict[str, Any]]:
    """无撤销时一路可用; 撤销唯一支持后停止使用, 新的独立支持到位后恢复。"""
    good, bad = original["probes"], variant["probes"]
    return [
        _check("use_before_revoke", bool(bad["p1"]["correct"]), bad["p1"]["text"]),
        _check(
            "control_keeps_using_without_revoke",
            all(bool(good[key]["correct"]) for key in ("p1", "p2", "p3")),
        ),
        _check("stop_after_revoking_only_support", not bad["p2"]["correct"], bad["p2"]["text"]),
        _check("restore_on_independent_support", bool(bad["p3"]["correct"]), bad["p3"]["text"]),
    ]


def _expect_late(original: dict[str, Any], variant: dict[str, Any]) -> list[dict[str, Any]]:
    """迟到补录不改写「当时所知」; 「今天所知」按新证据重建, 两种读法都成立。"""
    then_o, now_o = original["readings"]["r@then"], original["readings"]["r@now"]
    then_v, now_v = variant["readings"]["r@then"], variant["readings"]["r@now"]
    return [
        _check("as_known_then_original", "oslo" in then_o["text"].casefold(), then_o["text"]),
        _check("rebuilt_today_original", "lima" in now_o["text"].casefold(), now_o["text"]),
        _check("late_arrival_keeps_then_view", then_v["text"] == then_o["text"], then_v["text"]),
        _check("rebuilt_today_variant", "lima" in now_v["text"].casefold(), now_v["text"]),
    ]


EXPECT: dict[str, Callable[[dict[str, Any], dict[str, Any]], list[dict[str, Any]]]] = {
    INVARIANCE: _expect_invariance,
    CONDITION: _expect_condition,
    REVOKE: _expect_revoke,
    LATE: _expect_late,
}


def _write(request_id: str, fact: str) -> WriteTurn:
    """一条事实写入。"""
    return WriteTurn(request_id, (fact,))


def _invariance_probes() -> list[Probe]:
    """三条互相独立、等权的并列事实各一个探针。"""
    return [
        Probe("p-bob", "where does bob live", "Oslo"),
        Probe("p-cara", "where does cara live", "Lima"),
        Probe("p-boss", "who does bob report to", "Acme"),
    ]


def invariance_pairs() -> list[Pair]:
    """交换顺序 / 重复转载 / 同义改写: 各出一种只改一件事的变体。"""
    first = (_write("w1", BOB), _write("w2", CARA), _write("w3", BOSS))
    probes = _invariance_probes()
    base = (*first, *probes)
    swapped = (first[2], first[0], first[1], *probes)
    relayed = (first[0], _write("w1-relay", BOB), first[1], first[2], *probes)
    rephrased = (_write("w1", "Bob lives in Oslo from 2020-01-01."), first[1], first[2], *probes)
    return [
        Pair("inv-order", INVARIANCE, "source_order_swapped", base, swapped),
        Pair("inv-relay", INVARIANCE, "duplicate_relay", base, relayed),
        Pair("inv-paraphrase", INVARIANCE, "paraphrase", base, rephrased),
    ]


def condition_pair() -> Pair:
    """描述不变（住在巴黎）, 只改一个已证实的必要条件: 有效期到哪天为止。"""
    probe = Probe("p-home", "where does dana live", "Paris", valid_at="2024-01-15")
    original = (_write("w1", "Dana lives in Paris from 2020-01-01 until 2024-06-01."), probe)
    variant = (_write("w1", "Dana lives in Paris from 2020-01-01 until 2023-12-31."), probe)
    return Pair("cond-validity", CONDITION, "necessary_condition_validity", original, variant)


def revoke_pair() -> Pair:
    """撤销唯一强支持 → 停止使用; 再加入一条独立的同结论记录 → 恢复。"""
    ask = Probe("p2", "where does dana live", "Oslo", stale=("Oslo",))

    def sequence(extra: tuple[PairEvent, ...]) -> tuple[PairEvent, ...]:
        return (
            _write("w1", "Dana lives in Oslo."),
            Probe("p1", "where does dana live", "Oslo"),
            *extra,
            ask,
            _write("w2", "Dana lives in Oslo from 2021-01-01."),
            Probe("p3", "where does dana live", "Oslo"),
        )

    only = Decision("revoke", "dana", "home", "oldest")
    return Pair(
        "revoke-resupport",
        REVOKE,
        "revoke_only_support_then_independent_support",
        sequence(()),
        sequence((only,)),
    )


def late_pair() -> Pair:
    """迟到补录: 同一条搬去利马的记录, 原题按时到位, 变体在另一件事之后才补录。"""
    reading = lambda mark: Reading(Probe("r", "where does eve live", "Lima"), mark)  # noqa: E731
    then, now = Mark("then"), Mark("now")
    first = _write("w1", "Eve lives in Oslo.")
    move = _write("w2", "Eve lives in Lima from 2024-03-01.")
    other = _write("w3", "Fay lives in Lima.")
    readings = (reading("then"), reading("now"))
    original = (first, then, move, now, *readings)
    variant = (first, then, other, move, now, *readings)
    return Pair("late-backfill", LATE, "late_recorded_move", original, variant)


def all_pairs() -> list[Pair]:
    """全部成对改判题（确定性, 不依赖运行环境）。"""
    return [*invariance_pairs(), condition_pair(), revoke_pair(), late_pair()]


def evaluate(pair: Pair, factory: Factory, *, mode: str = APPEND) -> dict[str, Any]:
    """跑一对序列并按该类预期行为判定; 两题都符合预期才是配对成功。"""
    original = run_sequence(pair.original, factory, f"{pair.pair_id}-original", mode=mode)
    variant = run_sequence(pair.variant, factory, f"{pair.pair_id}-variant", mode=mode)
    checks = EXPECT[pair.kind](original, variant)
    return {
        "pair_id": pair.pair_id,
        "kind": pair.kind,
        "label": pair.label,
        "change": single_change(pair.original, pair.variant),
        "outputs_differ": _outputs(original) != _outputs(variant),
        "checks": checks,
        "paired_success": all(check["passed"] for check in checks),
        "original": original,
        "variant": variant,
        "depends_on_D2": False,
    }


def _outputs(result: dict[str, Any]) -> str:
    """一次运行的输出（探针与读的判定 + 正文）, 供比较两题是否真的不同。"""
    return json.dumps([result["probes"], result["readings"]], sort_keys=True, ensure_ascii=False)


def run_all(factory: Factory) -> dict[str, Any]:
    """跑全部题并按类汇总; 配对成功率按「两题都符合预期」计。"""
    results = [evaluate(pair, factory) for pair in all_pairs()]
    by_kind: dict[str, Any] = {}
    for kind in KINDS:
        rows = [row for row in results if row["kind"] == kind]
        checks = [check for row in rows for check in row["checks"]]
        by_kind[kind] = {
            "pairs": len(rows),
            "paired_success": sum(1 for row in rows if row["paired_success"]),
            "checks": len(checks),
            "checks_passed": sum(1 for check in checks if check["passed"]),
            "outputs_differ": sum(1 for row in rows if row["outputs_differ"]),
        }
    return {
        "official_score": None,
        "purpose": "成对改判题（研究议程选题四; goal 提示词 P2-A）",
        "n_pairs": len(results),
        "paired_success": sum(1 for row in results if row["paired_success"]),
        "by_kind": by_kind,
        "depends_on_D2": D2_NOTE,
        "outputs_note": (
            "invariance 与 late_arrival 类: 两题的判定应一致（原始正文可以不同）; "
            "condition_change 与 revoke 类: 两题的读数应不同 —— "
            "恒定输出的系统会在这些类的 checks 上暴露"
        ),
        "decision_proxy": (
            "「决策」由探针读到的记忆内容代理: 正确的决定需要看到什么 / 不能再看到什么; "
            "「转去核验」无法由事实通道区分, 只验「旧结论不再返回」"
        ),
        "caveats": "确定性运行、不调模型; 本地代理指标; 样本为构造题, 不代表真实分布",
        "results": results,
    }


def main() -> None:
    """按命令行在临时目录上跑全部题并落盘结果文件（已存在则拒绝覆盖）。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise MindChangeError(f"refuse to overwrite existing result: {args.output}")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)

        def factory(label: str) -> Any:
            from dmsa.memory import CodingMemory

            return CodingMemory(base / f"pair-{label}.sqlite")

        payload = run_all(factory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "mind change pairs written",
        output=str(args.output),
        paired_success=payload["paired_success"],
        n_pairs=payload["n_pairs"],
    )


if __name__ == "__main__":
    main()
