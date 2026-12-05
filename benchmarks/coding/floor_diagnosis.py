"""地板效应诊断：first_json / applicable / passed 三个数字各自的失败原因。

只读：只读 `benchmarks/results/public-frozen-fresh.json` 与当时的回答缓存
`.experiments/code-round4/frozen-ablation/fresh-cache/<prompt_hash>.json`。
不改解题器预算，不改任何已有结果文件，不调用模型。

本脚本只判定 first_json / applicable / passed 三个数字的失败原因；"证据是否被模型用上"
需要 prompt 正文，由 `benchmarks.coding.prompt_evidence_usage` 解码缓存的 `context` 后判定。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

MAIN_ARMS = ("fixed", "named", "observed")
SCHEDULE_ARMS = ("first256", "first384", "first512")
RANGE = re.compile(r"range outside shown lines or invalid replacement in (.+?): (\d+)-(\d+)")
SYNTAX = re.compile(r"Python syntax: (.+?) at line (\d+) in (.+)$")
TAIL = 60


def digest(obj: Any) -> str:
    """与 public_replay.digest 相同的规范化哈希。"""
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def classify(error: str) -> str:
    """把 edit_application 的错误串归入可统计的失败类别。"""
    if not error:
        return "none"
    if error.startswith("incomplete JSON or malformed edit"):
        return "truncated_or_malformed_json"
    if error.startswith("Python syntax"):
        return "python_syntax_error"
    if error.startswith("range outside shown lines"):
        return "edited_outside_shown_lines"
    return "other"


def parse_error(answer: str) -> dict[str, Any]:
    """记录 JSON 解析失败的位置与片段, 用于判断是截断还是结构错误。"""
    try:
        json.loads(answer)
    except (ValueError, TypeError) as exc:
        pos = getattr(exc, "pos", None)
        return {
            "json_parseable": False,
            "error": str(exc),
            "error_pos": pos,
            "response_chars": len(answer),
            "tail": answer[-TAIL:],
        }
    return {"json_parseable": True, "response_chars": len(answer)}


def load_answer(cache: Path, key: str) -> dict[str, Any] | None:
    """读取一次生成的真实回答与 token 统计。"""
    path = cache / (key + ".json")
    if not path.exists():
        return None
    return json.loads(path.read_text("utf8"))


def main() -> None:
    """对每条执行记录给出首轮截断证据、失败类别与可判定的"证据未用"代理指标。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = json.loads(args.results.read_text("utf8"))
    rows = results["rows"]
    cases: list[dict[str, Any]] = []
    missing_cache = 0
    mismatched = 0
    for row in rows:
        attempts = []
        for index, key in enumerate(row["prompt_hashes"]):
            entry = load_answer(args.cache, key)
            if entry is None:
                missing_cache += 1
                continue
            if digest(entry["response"]) != row["answer_hashes"][index]:
                mismatched += 1
            attempts.append(
                {
                    "prompt_hash": key,
                    "eval_count": entry.get("eval_count"),
                    "prompt_eval_count": entry.get("prompt_eval_count"),
                    "done": entry.get("done"),
                    "done_reason": entry.get("done_reason"),
                    "response_chars": len(entry["response"]),
                    **parse_error(entry["response"]),
                }
            )
        first = attempts[0] if attempts else None
        cases.append(
            {
                "repo": row["repo"],
                "task": row["task"],
                "kind": row["kind"],
                "noise": row["noise"],
                "arm": row["arm"],
                "first_limit": row["first_limit"],
                "first_complete": row["first_complete"],
                "final_complete": row["final_complete"],
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "initial_status": row["initial_status"],
                "initial_error": row["initial_error"],
                "final_error": row["final_error"],
                "initial_error_category": classify(row["initial_error"]),
                "final_error_category": classify(row["final_error"]),
                "edit_status": row["edit_status"],
                "test_exit": row["test_exit"],
                "pass": row["pass"],
                "visible_hash": row["visible_hash"],
                "source_hash": row["source_hash"],
                "visible_changed": row["visible_changed"],
                "source_changed": row["source_changed"],
                "attempts": attempts,
                "first_attempt_done_reason": first.get("done_reason") if first else None,
                "first_attempt_eval_count": first.get("eval_count") if first else None,
                "first_attempt_json_parseable": first.get("json_parseable") if first else None,
                "first_attempt_error_pos": first.get("error_pos") if first else None,
                "first_attempt_tail": first.get("tail") if first else None,
            }
        )

    def arm_rows(arm: str) -> list[dict[str, Any]]:
        return [c for c in cases if c["arm"] == arm]

    summary: dict[str, Any] = {}
    for arm in MAIN_ARMS + SCHEDULE_ARMS:
        subset = arm_rows(arm)
        if not subset:
            continue
        incomplete = [c for c in subset if not c["first_complete"]]
        summary[arm] = {
            "executions": len(subset),
            "first_json": sum(1 for c in subset if c["first_complete"]),
            "final_json": sum(1 for c in subset if c["final_complete"]),
            "applicable": sum(1 for c in subset if c["edit_status"] == "edited"),
            "passed": sum(1 for c in subset if c["pass"]),
            "first_limit_values": sorted({c["first_limit"] for c in subset}),
            "first_incomplete_count": len(incomplete),
            "first_incomplete_done_reason": dict(
                Counter(str(c["first_attempt_done_reason"]) for c in incomplete)
            ),
            "first_incomplete_eval_count_vs_limit": dict(
                Counter(
                    f"eval={c['first_attempt_eval_count']} limit={c['first_limit']}"
                    for c in incomplete
                )
            ),
            "first_incomplete_json_parseable": dict(
                Counter(str(c["first_attempt_json_parseable"]) for c in incomplete)
            ),
            "initial_error_categories": dict(
                Counter(c["initial_error_category"] for c in subset)
            ),
            "final_error_categories": dict(Counter(c["final_error_category"] for c in subset)),
            "edited_but_failed": sum(
                1 for c in subset if c["edit_status"] == "edited" and not c["pass"]
            ),
        }
    ranges = []
    for case in cases:
        for text in (case["initial_error"], case["final_error"]):
            found = RANGE.search(text or "")
            if found:
                ranges.append(
                    {"repo": case["repo"], "task": case["task"], "arm": case["arm"],
                     "path": found.group(1), "first": int(found.group(2)),
                     "last": int(found.group(3))}
                )
    output = {
        "source_results": str(args.results),
        "answer_cache": str(args.cache),
        "output_limit": results.get("output_limit"),
        "history_budget": results.get("history_budget"),
        "source_budget": results.get("source_budget"),
        "model_name": results.get("model_name"),
        "cache_entries_missing": missing_cache,
        "cache_digest_mismatch": mismatched,
        "arm_summary": summary,
        "edited_outside_shown_lines": ranges,
        "unverifiable": (
            "本脚本只读结果文件与回答缓存的 response 字段, 不解码 prompt; "
            "“证据已进 prompt 但模型没用上”由 benchmarks.coding.prompt_evidence_usage "
            "从缓存的 context token 序列完整恢复 prompt 后判定, 见 "
            "benchmarks/results/prompt-evidence-usage-1205.json。"
        ),
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8")
    print("missing_cache", missing_cache, "digest_mismatch", mismatched)
    for arm, item in summary.items():
        print(arm, json.dumps(item, ensure_ascii=False))


if __name__ == "__main__":
    main()
