"""把预算消融回执按（题、噪声、重复）配对，输出与基线臂的逐行对比表。

为什么需要它：:func:`benchmarks.coding.budget_summary.summarize` 只给每臂的计数，回答不了
「同一题、同一噪声、同一重复下，把预算从 256 提到 512 之后 ``first_complete`` / ``pass`` /
token 各自怎么变」。本模块只读回执，不做任何生成或判分，也不改任何已有结果文件。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

KEY_FIELDS = ("project", "task", "noise", "repeat")


def load_rows(experiment: Path) -> list[dict[str, Any]]:
    """读取实验目录下全部回执；目录不存在或没有回执时抛出 DMSAError。"""
    root = experiment / "receipts"
    if not root.is_dir():
        raise DMSAError(f"receipt directory not found: {root}")
    paths = sorted(root.rglob("*.json"))
    if not paths:
        raise DMSAError(f"no receipts under {root}")
    return [json.loads(path.read_text("utf8")) for path in paths]


def pair_key(row: dict[str, Any]) -> tuple[str, str, str, int]:
    """回执的配对键：题、噪声、重复；臂名不参与，保证跨臂可配。"""
    return (
        str(row["project"]),
        str(row["task"]),
        str(row["noise"]),
        int(row["repeat"]),
    )


def _first_attempt(row: dict[str, Any]) -> dict[str, Any] | None:
    """首轮 attempt；残缺载荷行没有 attempt，返回 None。"""
    attempts = row.get("attempts") or []
    return attempts[0] if attempts else None


def _final_attempt(row: dict[str, Any]) -> dict[str, Any] | None:
    """最终 attempt；没有 attempt 时返回 None。"""
    attempts = row.get("attempts") or []
    return attempts[-1] if attempts else None


def _token_per_attempt(row: dict[str, Any]) -> float | None:
    """按 attempt 归一的输入 token；没有 attempt 时返回 None。"""
    attempts = row.get("attempts") or []
    if not attempts:
        return None
    return round(float(row["input_tokens"]) / len(attempts), 1)


def _side(row: dict[str, Any]) -> dict[str, Any]:
    """回执在对比表里的一侧：只取与预算相关的可比较字段。

    旧格式回执没有 ``status`` 与 ``evidence_mode`` 字段，这里不推断其取值，只记成
    ``legacy_no_status`` / ``None``，由 ``_totals`` 单独统计缺失条数。
    """
    first = _first_attempt(row)
    final = _final_attempt(row)
    status = row.get("status")
    return {
        "arm": row["arm"],
        "evidence_budget": row["evidence_budget"],
        "first_limit": row["first_limit"],
        "evidence_mode": row.get("evidence_mode"),
        "status": status if status is not None else "legacy_no_status",
        "first_complete": bool(row["first_complete"]),
        "edit_status": row["edit_status"],
        "initial_status": row["initial_status"],
        "initial_error": row["initial_error"],
        "pass": bool(row["pass"]),
        "judged": bool(row["judged"]),
        "test_exit": row["test_exit"],
        "input_tokens": int(row["input_tokens"]),
        "output_tokens": int(row["output_tokens"]),
        "attempts": len(row.get("attempts") or []),
        "token_per_attempt": _token_per_attempt(row),
        "prompt_tokens_first": first["prompt_tokens"] if first else None,
        "eval_count_first": first["eval_count"] if first else None,
        "done_reason_first": first["done_reason"] if first else None,
        "evidence_tokens_first": first["evidence_tokens"] if first else None,
        "evidence_truncated_first": first["evidence_truncated"] if first else None,
        "hunks_first": first["hunks"] if first else None,
        "hunks_actionable_first": first["hunks_actionable"] if first else None,
        "category_final": final["category"] if final else None,
        "evidence_digest": row["evidence_digest"],
    }


def _token_per_attempt_total(sides: list[dict[str, Any]]) -> float | None:
    """一侧按 attempt 归一的输入 token；没有任何 attempt 时返回 None。"""
    attempts = sum(side["attempts"] for side in sides)
    if not attempts:
        return None
    return round(sum(side["input_tokens"] for side in sides) / attempts, 1)


def _totals(sides: list[dict[str, Any]]) -> dict[str, Any]:
    """一侧的计数汇总：完整率、可应用率、通过率、hunk 可执行率与 token。"""
    rows = len(sides)
    with_attempts = [side for side in sides if side["attempts"]]
    hunks = sum(int(side["hunks_first"] or 0) for side in with_attempts)
    actionable = sum(int(side["hunks_actionable_first"] or 0) for side in with_attempts)
    return {
        "rows": rows,
        "status_missing": sum(int(side["status"] == "legacy_no_status") for side in sides),
        "evidence_mode_missing": sum(int(side["evidence_mode"] is None) for side in sides),
        "first_complete": sum(int(side["first_complete"]) for side in sides),
        "applicable": sum(int(side["edit_status"] == "edited") for side in sides),
        "passed": sum(int(side["pass"]) for side in sides),
        "incomplete_generation": sum(
            int(side["status"] == "incomplete_generation") for side in sides
        ),
        "evidence_truncated_first": sum(
            int(bool(side["evidence_truncated_first"])) for side in with_attempts
        ),
        "hunks_first": hunks,
        "hunks_actionable_first": actionable,
        "hunks_actionable_rate": round(actionable / hunks, 4) if hunks else None,
        "input_tokens": sum(side["input_tokens"] for side in sides),
        "output_tokens": sum(side["output_tokens"] for side in sides),
        "attempts": sum(side["attempts"] for side in sides),
        "token_per_attempt": _token_per_attempt_total(sides),
        "initial_status": dict(Counter(side["initial_status"] for side in sides)),
        "initial_error": dict(Counter(str(side["initial_error"]) for side in sides)),
        "category_final": dict(Counter(str(side["category_final"]) for side in sides)),
    }


def compare(
    rows: list[dict[str, Any]],
    baseline: str,
    arm: str,
) -> dict[str, Any]:
    """把 arm 与 baseline 按配对键对齐；只在一侧出现的键记入 unmatched。"""
    left = {pair_key(row): row for row in rows if row["arm"] == baseline}
    right = {pair_key(row): row for row in rows if row["arm"] == arm}
    if not left:
        raise DMSAError(f"no receipts for baseline arm: {baseline}")
    if not right:
        raise DMSAError(f"no receipts for arm: {arm}")
    keys = sorted(set(left) & set(right))
    if not keys:
        raise DMSAError(f"no paired keys between {baseline} and {arm}")
    pairs = []
    for key in keys:
        base_side = _side(left[key])
        arm_side = _side(right[key])
        pairs.append(
            {
                "project": key[0],
                "task": key[1],
                "noise": key[2],
                "repeat": key[3],
                "evidence_digest_identical": base_side["evidence_digest"]
                == arm_side["evidence_digest"],
                "baseline": base_side,
                "arm": arm_side,
                "delta": {
                    "first_complete": int(arm_side["first_complete"])
                    - int(base_side["first_complete"]),
                    "pass": int(arm_side["pass"]) - int(base_side["pass"]),
                    "input_tokens": arm_side["input_tokens"] - base_side["input_tokens"],
                    "output_tokens": arm_side["output_tokens"] - base_side["output_tokens"],
                    "prompt_tokens_first": (
                        None
                        if base_side["prompt_tokens_first"] is None
                        or arm_side["prompt_tokens_first"] is None
                        else arm_side["prompt_tokens_first"] - base_side["prompt_tokens_first"]
                    ),
                    "hunks_actionable_first": (
                        None
                        if base_side["hunks_actionable_first"] is None
                        or arm_side["hunks_actionable_first"] is None
                        else arm_side["hunks_actionable_first"]
                        - base_side["hunks_actionable_first"]
                    ),
                },
            }
        )
    unmatched = {
        "baseline_only": [list(key) for key in sorted(set(left) - set(right))],
        "arm_only": [list(key) for key in sorted(set(right) - set(left))],
    }
    return {
        "baseline": baseline,
        "arm": arm,
        "paired_keys": len(keys),
        "unmatched": unmatched,
        "baseline_totals": _totals([pair["baseline"] for pair in pairs]),
        "arm_totals": _totals([pair["arm"] for pair in pairs]),
        "changed": {
            "first_complete": [
                [pair["project"], pair["task"][:7], pair["noise"], pair["repeat"]]
                for pair in pairs
                if pair["baseline"]["first_complete"] != pair["arm"]["first_complete"]
            ],
            "pass": [
                [pair["project"], pair["task"][:7], pair["noise"], pair["repeat"]]
                for pair in pairs
                if pair["baseline"]["pass"] != pair["arm"]["pass"]
            ],
            "edit_status": [
                [pair["project"], pair["task"][:7], pair["noise"], pair["repeat"]]
                for pair in pairs
                if pair["baseline"]["edit_status"] != pair["arm"]["edit_status"]
            ],
        },
        "evidence_digest_identical": sum(
            int(pair["evidence_digest_identical"]) for pair in pairs
        ),
        "pairs": pairs,
    }


def build(experiment: Path, baseline: str, arms: list[str]) -> dict[str, Any]:
    """读回执并对每个臂给出与基线的配对表；臂名不在回执里时抛出 DMSAError。"""
    rows = load_rows(experiment)
    present = {row["arm"] for row in rows}
    unknown = [arm for arm in arms if arm not in present]
    if unknown:
        raise DMSAError(f"arms without receipts: {unknown}")
    if baseline not in present:
        raise DMSAError(f"baseline arm without receipts: {baseline}")
    return {
        "purpose": "预算与装包臂相对基线臂的逐行配对对比（同一题、同一噪声、同一重复）",
        "scope": "只读回执；不生成、不判分、不修改任何已有结果文件",
        "experiment": str(experiment),
        "receipts": len(rows),
        "baseline": baseline,
        "arms": arms,
        "comparisons": [compare(rows, baseline, arm) for arm in arms],
    }


def main() -> None:
    """命令行入口：读实验目录回执并写出新的配对结果文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--arms", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    arms = [name for name in args.arms.split(",") if name]
    if not arms:
        raise DMSAError("no arms given")
    payload = build(args.experiment.resolve(), args.baseline, arms)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info("paired comparison written", output=str(args.output), arms=arms)


if __name__ == "__main__":
    main()
