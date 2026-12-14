"""把人工 oracle 标注接进独立队列门禁，并给出等长对照的可采纳性判定。

为什么单独一层：:mod:`benchmarks.coding.oracle_labels` 只负责标注与长度核算，不做门禁
决策；本模块把「哪些 item 可以进第四臂（等长对照）」这件事做成机器可判定的准入结果，
并**拒绝**在等长条件不满足时把它算作等长对照。

口径：第四臂要求 oracle 组与对照组字符长度相差 ≤5%，否则长度与内容混淆、结论不成立。
候选池里没有等长组合的 item 只能进「条数等长」或「语义相关」对照，不能进等长对照。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

TOLERANCE = 0.05
SLICES = ("bug/relevant", "bug/noisy", "feature/relevant", "feature/noisy")


def slice_of(row: dict[str, Any]) -> str:
    """拼出该 item 所属的四子项切片名。"""
    return f"{row['kind']}/{row['noise']}"


def admit(row: dict[str, Any]) -> dict[str, Any]:
    """按长度口径给出逐档准入判定；不满足的档必须写明被什么条件挡下。"""
    labelled = row.get("status") == "labelled"
    char_ok = bool(row.get("char_length_within_5pct"))
    count_ok = (
        row.get("count_length_diff_ratio") is not None
        and row["count_length_diff_ratio"] <= TOLERANCE
    )
    if not labelled:
        reason = "no_control_group_labelled"
    elif char_ok:
        reason = "admitted"
    elif count_ok:
        reason = "blocked_char_length_out_of_tolerance"
    else:
        reason = "blocked_char_and_count_length_out_of_tolerance"
    return {
        "admissible_for_equal_length_control": labelled and char_ok,
        "admissible_for_count_length_control": labelled and count_ok,
        "reason": reason,
        "char_length_diff_ratio": row.get("char_length_diff_ratio"),
        "count_length_diff_ratio": row.get("count_length_diff_ratio"),
        "n_char_matched_alternatives": row.get("n_char_matched_alternatives", 0),
    }


def bind(labels: dict[str, Any]) -> dict[str, Any]:
    """把标注结果折成门禁准入表，并统计每个子项能真正用几对。"""
    rows: list[dict[str, Any]] = []
    for row in labels["cases"]:
        decision = admit(row)
        rows.append(
            {
                "repo": row["repo"],
                "task": row["task"],
                "kind": row["kind"],
                "noise": row["noise"],
                "slice": slice_of(row),
                "reference_status": (
                    "human_labelled" if row.get("status") == "labelled" else "oracle_only"
                ),
                "oracle_ids": row.get("oracle_ids", []),
                "control_ids": row.get("control_ids", []),
                **decision,
            }
        )
    per_slice: dict[str, dict[str, int]] = {
        name: {"labelled": 0, "equal_length": 0} for name in SLICES
    }
    for row in rows:
        bucket = per_slice.setdefault(row["slice"], {"labelled": 0, "equal_length": 0})
        bucket["labelled"] += 1
        bucket["equal_length"] += int(row["admissible_for_equal_length_control"])
    equal = [r for r in rows if r["admissible_for_equal_length_control"]]
    blocked = [r for r in rows if not r["admissible_for_equal_length_control"]]
    return {
        "official_score": None,
        "purpose": "人工 oracle 标注接进独立队列门禁的准入判定",
        "tolerance": TOLERANCE,
        "n_items": len(rows),
        "n_labelled": sum(1 for r in rows if r["reference_status"] == "human_labelled"),
        "n_admissible_equal_length": len(equal),
        "n_blocked": len(blocked),
        "per_slice": per_slice,
        "rows": rows,
        "claims": {
            "equal_length_control_supported_for": [f"{r['repo']}/{r['task'][:7]}" for r in equal],
            "equal_length_control_unavailable_for": [
                f"{r['repo']}/{r['task'][:7]}:{r['reason']}" for r in blocked
            ],
            "statement": (
                "第四臂（同源等长对照）只在 admissible_equal_length 的 item 上成立；"
                "被 blocked 的 item 若进对照，只能主张条数等长或语义相关，"
                "不得当作等长对照，否则长度与内容混淆。"
            ),
        },
    }


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = bind(json.loads(args.labels.read_text("utf8")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    brief = {
        key: report[key]
        for key in ("n_items", "n_labelled", "n_admissible_equal_length", "n_blocked")
    }
    print(json.dumps({**brief, "per_slice": report["per_slice"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
