"""把人工 oracle 标注接进独立队列报告，随行带上第四臂等长对照准入.

只读既有落盘产物（cohort 报告、`oracle-labels-1205.json`、`oracle_gate.admit`
口径），不重跑模型、不改写输入；输出是新文件。等长对照（第四臂）只在
``admissible_for_equal_length_control`` 为真的行上成立，被条件挡下的行如实
保留拒绝理由，不得当作等长对照使用。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.coding.oracle_gate import admit, slice_of


def join(cohort: dict[str, Any], labels: dict[str, Any]) -> dict[str, Any]:
    """按 ``(repo, task, noise)`` 把标注折进 cohort 行，返回新报告."""
    if not isinstance(labels.get("cases"), list):
        raise ValueError("oracle join: labels 缺少 cases 列表")
    if not isinstance(cohort.get("rows"), list):
        raise ValueError("oracle join: cohort 缺少 rows 列表")
    index = {
        (case["repo"], case["task"], case["noise"]): case
        for case in labels["cases"]
    }
    rows: list[dict[str, Any]] = []
    per_slice: dict[str, dict[str, int]] = {}
    for source in cohort["rows"]:
        case = index.get((source["repo"], source["task"], source["noise"]))
        if case is None:
            oracle: dict[str, Any] = {
                "status": "missing_human_label",
                "reason": "no_label_case",
            }
        elif case.get("status") != "labelled":
            oracle = {
                "status": "oracle_only",
                "oracle_ids": case.get("oracle_ids", []),
                "reason": "control_group_not_labelled",
            }
        else:
            oracle = {
                "status": "human_labelled",
                "oracle_ids": case.get("oracle_ids", []),
                "control_ids": case.get("control_ids", []),
                "oracle_confidence": case.get("oracle_confidence"),
            }
        decision = admit(case) if case is not None else None
        row = {**source, "oracle": oracle, "equal_length_control": decision}
        rows.append(row)
        bucket = per_slice.setdefault(
            slice_of(source),
            {"rows": 0, "human_labelled": 0, "equal_length_admissible": 0},
        )
        bucket["rows"] += 1
        bucket["human_labelled"] += int(oracle["status"] == "human_labelled")
        bucket["equal_length_admissible"] += int(
            bool(decision and decision["admissible_for_equal_length_control"])
        )
    return {
        "official_score": None,
        "purpose": "把人工 oracle 标注接进独立队列报告（等长对照准入随行）",
        "inputs": {
            "cohort_rows": len(cohort["rows"]),
            "label_cases": len(labels["cases"]),
        },
        "rows": rows,
        "per_slice": per_slice,
        "claims": {
            "statement": (
                "oracle.status=human_labelled 的行可用人工最佳历史证据；"
                "第四臂（同源等长对照）仅在 equal_length_control."
                "admissible_for_equal_length_control 为真的行上成立，"
                "被条件挡下的行只能主张条数等长或语义相关对照。"
            ),
        },
    }


def main() -> int:
    """命令行入口：读两份产物，写出接进标注后的新报告。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = join(
        json.loads(args.cohort.read_text(encoding="utf-8")),
        json.loads(args.labels.read_text(encoding="utf-8")),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report["per_slice"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
