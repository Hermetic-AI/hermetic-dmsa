"""为独立队列与 cattrs 队列标注人工最佳历史证据（oracle）与同源但不能区分的对照。

标注纪律与标注数据见 :mod:`benchmarks.coding.oracle_label_data`；本脚本只负责校验、
计算两组长度差异、穷举字符口径下可行的对照组合并落盘。不运行任何测试。

"两组长度"在本文件里定义为**所选证据的条数**；同时如实报告两组正文字符总数及其
差异比例，字符口径不满足 5% 的 case 会显式标出。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.coding.oracle_label_data import LABELS


def resolve(item: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
    """按 request_id 前缀在 item 历史里定位真实记录。"""
    found = [turn for turn in item["history"] if turn["request_id"].startswith(prefix)]
    if len(found) != 1:
        raise ValueError(f"prefix {prefix} matched {len(found)} turns")
    return found


def chars(turns: list[dict[str, Any]]) -> int:
    """所选证据的正文总字符数。"""
    return sum(len(m["content"]) for turn in turns for m in turn["messages"])


def char_matched_alternatives(
    item: dict[str, Any], oracle: list[dict[str, Any]], tolerance: float = 0.05
) -> list[dict[str, Any]]:
    """穷举该 item 历史里所有非空对照组合, 列出字符数与 oracle 相差 ≤ tolerance 的那些。

    这是"字符口径下候选池做不到"的机器证据: 组合数是 2^n-1, n ≤ 7, 直接全枚举。
    """
    oracle_ids = {t["request_id"] for t in oracle}
    pool = [t for t in item["history"] if t["request_id"] not in oracle_ids]
    target = chars(oracle)
    found: list[dict[str, Any]] = []
    for mask in range(1, 1 << len(pool)):
        subset = [pool[i] for i in range(len(pool)) if mask >> i & 1]
        total = chars(subset)
        ratio = abs(total - target) / max(total, target)
        if ratio <= tolerance:
            found.append(
                {
                    "request_ids": [t["request_id"] for t in subset],
                    "subjects": [t["messages"][0]["content"] for t in subset],
                    "chars": total,
                    "char_length_diff_ratio": ratio,
                }
            )
    return sorted(found, key=lambda row: (row["char_length_diff_ratio"], row["chars"]))


def main() -> None:
    """校验标注并落盘。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases: list[dict[str, Any]] = []
    for path in args.plan:
        plan = json.loads(path.read_text("utf8"))
        for item in plan["items"]:
            case = item["case"]
            key = (case["repo"], case["task"][:7], item["noise"])
            label = LABELS.get(key)
            row: dict[str, Any] = {
                "source_plan": str(path),
                "repo": case["repo"],
                "task": case["task"],
                "kind": case["kind"],
                "split": case["split"],
                "noise": item["noise"],
                "query": case["query"],
                "n_history_turns": len(item["history"]),
                "available_request_ids": [t["request_id"] for t in item["history"]],
                "previous_reference_status": item["reference_status"],
            }
            if label is None:
                raise ValueError(f"no label for {key}; every item must carry an oracle")
            oracle = [t for p in label["oracle_ids"] for t in resolve(item, p)]
            control = [t for p in label["control_ids"] for t in resolve(item, p)]
            oracle_chars, control_chars = chars(oracle), chars(control)
            alternatives = char_matched_alternatives(item, oracle)
            row.update(
                status="labelled" if control else "oracle_only",
                oracle_ids=[t["request_id"] for t in oracle],
                oracle_subjects=[t["messages"][0]["content"] for t in oracle],
                oracle_reason=label["oracle_reason"],
                oracle_confidence=label["oracle_confidence"],
                control_ids=[t["request_id"] for t in control],
                control_subjects=[t["messages"][0]["content"] for t in control],
                control_reason=label["control_reason"],
                control_relatedness=label.get("control_relatedness", "strong"),
                control_relatedness_reason=label.get("control_relatedness_reason", ""),
                note=label.get("note", ""),
                n_oracle=len(oracle),
                n_control=len(control),
                oracle_chars=oracle_chars,
                control_chars=control_chars,
                n_char_matched_alternatives=len(alternatives),
                char_matched_alternatives=alternatives,
            )
            semantic = [
                t
                for p in label.get("control_semantic_alternative_ids", [])
                for t in resolve(item, p)
            ]
            if semantic:
                row["control_semantic_alternative_ids"] = [t["request_id"] for t in semantic]
                row["control_semantic_alternative_subjects"] = [
                    t["messages"][0]["content"] for t in semantic
                ]
                row["control_semantic_alternative_chars"] = chars(semantic)
                row["control_semantic_alternative_reason"] = label[
                    "control_semantic_alternative_reason"
                ]
            if control:
                row["count_length_diff_ratio"] = (
                    abs(len(oracle) - len(control)) / max(len(oracle), len(control))
                )
                row["char_length_diff_ratio"] = (
                    abs(oracle_chars - control_chars) / max(oracle_chars, control_chars)
                )
                row["char_length_within_5pct"] = row["char_length_diff_ratio"] <= 0.05
            else:
                row["count_length_diff_ratio"] = None
                row["char_length_diff_ratio"] = None
                row["char_length_within_5pct"] = None
            cases.append(row)
    labelled = [c for c in cases if c["status"] == "labelled"]
    output = {
        "source_plans": [str(p) for p in args.plan],
        "selection_discipline": (
            "只用 case.query 与该 item 自己的历史正文；未使用 case.nodes、calibration "
            "或任何修复后测试；未运行任何测试。"
        ),
        "length_definition": (
            "两组长度定义为所选证据的条数（oracle_ids 与 control_ids 的元素个数）；"
            "同时报告两组正文字符总数与差异比例。control_ids 优先取字符口径下与 oracle "
            "相差 <=5% 的等长组合（第四臂要求等长，否则长度与内容混淆）；"
            "若该 item 候选池里不存在等长组合，则退回主题最相关的一条并在 "
            "char_length_within_5pct 里如实标 false。主题更相关但不等长的候选记在 "
            "control_semantic_alternative_* 里。char_matched_alternatives 是对每个 item "
            "历史做 2^n-1 全枚举后、字符数与 oracle 相差 <=5% 的全部对照组合。"
        ),
        "n_items": len(cases),
        "n_items_with_oracle": sum(1 for c in cases if c["oracle_ids"]),
        "n_labelled_with_both_groups": len(labelled),
        "n_count_length_within_5pct": sum(
            1 for c in labelled if c["count_length_diff_ratio"] <= 0.05
        ),
        "n_char_length_within_5pct": sum(1 for c in labelled if c["char_length_within_5pct"]),
        "n_cases_with_char_matched_alternative": sum(
            1 for c in cases if c["n_char_matched_alternatives"]
        ),
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8")
    print(
        "items",
        output["n_items"],
        "with_oracle",
        output["n_items_with_oracle"],
        "both_groups",
        output["n_labelled_with_both_groups"],
        "count<=5%",
        output["n_count_length_within_5pct"],
        "char<=5%",
        output["n_char_length_within_5pct"],
        "char_alt_exists",
        output["n_cases_with_char_matched_alternative"],
    )
    for case in cases:
        print(
            case["repo"],
            case["task"][:7],
            case["noise"],
            case["status"],
            "oracle_conf",
            case["oracle_confidence"],
            "chars",
            case["oracle_chars"],
            case["control_chars"],
            "char_alts",
            case["n_char_matched_alternatives"],
        )


if __name__ == "__main__":
    main()
