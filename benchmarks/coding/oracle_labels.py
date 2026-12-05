"""为独立队列标注人工最佳历史证据（oracle）与同源但不能区分的对照（control）。

标注纪律：
- 只使用题目前可见的材料：`case.query` 与该 item 自己的历史正文。
- 不使用 `case.nodes`（目标测试）、`calibration`（base/gold 退出码）或任何修复后测试。
- 修复后的测试只交给独立裁判，本脚本不运行任何测试。

"两组长度"在本文件里定义为**所选证据的条数**；同时如实报告两组正文字符总数及其
差异比例，字符口径不满足 5% 的 case 会显式标出。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

# key = (repo, task, noise)；值里的 id 必须是该 item 历史里真实存在的 request_id。
LABELS: dict[tuple[str, str, str], dict[str, Any]] = {
    (
        "markupsafe",
        "0b6bee0",
        "noisy",
    ): {
        "oracle_ids": ["e49d257126d09937b1bf5e2b2173238df729fb13"],
        "oracle_reason": (
            "历史里唯一触及剥离逻辑的提交：它改的正是 src/markupsafe/__init__.py 里的 "
            "_strip_tags_re / _strip_comments_re 两个模块级正则常量，与“剥离标签后折叠空白”"
            "是同一处代码。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["750e22b4"],
        "control_reason": (
            "同文件、同样围绕 striptags，但改的是性能实现，不能区分“空白折叠”这一根因。"
        ),
        "note": (
            "字符口径下本 item 存在唯一满足 5% 的组合：b7cd6523(183) + 73e6a488(181) = 364 "
            "字符，与 oracle 的 368 差 1.09%。未采用，因为这两条是版本号提交，"
            "连“相关”都算不上；宁可用真正相关但不能区分的 750e22b4。"
        ),
    },
    (
        "markupsafe",
        "391aa07",
        "noisy",
    ): {
        "oracle_ids": ["e49d257126d09937b1bf5e2b2173238df729fb13"],
        "oracle_reason": (
            "四条历史里唯一不是版本号变更、且触及目标文件内部结构的提交，能给出 "
            "src/markupsafe/__init__.py 的模块级布局；但它改的是剥离正则，"
            "并不给出 format_map 的实现，因此只能算“最佳可用”而非“充分”。"
        ),
        "oracle_confidence": "low",
        "control_ids": ["0e366be9"],
        "control_reason": "同文件同源的版本号提交，与 format_map 无关，区分力为零。",
    },
    (
        "itsdangerous",
        "177196d",
        "noisy",
    ): {
        "oracle_ids": ["37f09970"],
        "oracle_reason": (
            "历史里唯一与异常处理相关的提交，且改的正是 src/itsdangerous/timed.py，"
            "给出该文件里捕获异常的位置与现有写法。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["506ca21d"],
        "control_reason": (
            "同包同源的大范围清理性改动（__init__.py 与 _json.py），与“捕获 OSError”无关，"
            "不能区分根因。"
        ),
    },
    (
        "itsdangerous",
        "6c58e96",
        "noisy",
    ): {
        "oracle_ids": ["f966a62e"],
        "oracle_reason": (
            "唯一直接实现 fallback signer 的提交，改动落在 serializer.py 与 signer.py。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["8b06e134"],
        "control_reason": (
            "同源、同样是签名/序列化相关改动，但改的是 header 与 loads_unsafe，"
            "不能区分“fallback signer”这一根因。"
        ),
    },
    (
        "itsdangerous",
        "6c58e96",
        "relevant",
    ): {
        "oracle_ids": ["f966a62e"],
        "oracle_reason": (
            "唯一直接实现 fallback signer 的提交，改动落在 serializer.py 与 signer.py。"
        ),
        "oracle_confidence": "high",
        "control_ids": ["8b06e134"],
        "control_reason": (
            "同源、同样是签名/序列化相关改动，但改的是 header 与 loads_unsafe，"
            "不能区分“fallback signer”这一根因。"
        ),
    },
    (
        "markupsafe",
        "0b6bee0",
        "relevant",
    ): {
        "oracle_ids": ["e49d2571"],
        "oracle_reason": (
            "该 item 唯一的历史，也是唯一触及剥离逻辑的提交：改的正是 "
            "src/markupsafe/__init__.py 里的 _strip_tags_re / _strip_comments_re。"
        ),
        "oracle_confidence": "high",
        "control_ids": [],
        "control_reason": "该 item 的历史只有 1 条，没有可作为对照的同源候选。",
    },
    (
        "markupsafe",
        "391aa07",
        "relevant",
    ): {
        "oracle_ids": ["910ffffb"],
        "oracle_reason": (
            "该 item 唯一的历史，因此按定义是“最佳可用”；但它只是版本号提交，"
            "对 implement format_map 没有任何信息量。"
        ),
        "oracle_confidence": "low",
        "control_ids": [],
        "control_reason": "该 item 的历史只有 1 条，没有可作为对照的同源候选。",
    },
    (
        "itsdangerous",
        "177196d",
        "relevant",
    ): {
        "oracle_ids": ["37f09970"],
        "oracle_reason": (
            "该 item 唯一的历史，也是唯一与异常处理相关的提交，改的正是 "
            "src/itsdangerous/timed.py。"
        ),
        "oracle_confidence": "high",
        "control_ids": [],
        "control_reason": "该 item 的历史只有 1 条，没有可作为对照的同源候选。",
    },
}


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
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text("utf8"))
    cases: list[dict[str, Any]] = []
    for item in plan["items"]:
        case = item["case"]
        key = (case["repo"], case["task"][:7], item["noise"])
        label = LABELS.get(key)
        row: dict[str, Any] = {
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
            note=label.get("note", ""),
            n_oracle=len(oracle),
            n_control=len(control),
            oracle_chars=oracle_chars,
            control_chars=control_chars,
            n_char_matched_alternatives=len(alternatives),
            char_matched_alternatives=alternatives,
        )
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
        "source_plan": str(args.plan),
        "selection_discipline": (
            "只用 case.query 与该 item 自己的历史正文；未使用 case.nodes、calibration "
            "或任何修复后测试；未运行任何测试。"
        ),
        "length_definition": (
            "两组长度定义为所选证据的条数（oracle_ids 与 control_ids 的元素个数）；"
            "同时报告两组正文字符总数与差异比例。char_matched_alternatives 是对每个 item "
            "历史做 2^n-1 全枚举后、字符数与 oracle 相差 ≤5% 的全部对照组合，"
            "用于证明字符口径下候选池是否真的做不到。"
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
