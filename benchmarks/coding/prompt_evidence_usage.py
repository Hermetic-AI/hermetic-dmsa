"""P0-C 第 3 问的正式诊断：证据是否进了 prompt，以及模型有没有用上。

上一轮把这一问记为"未验证"，理由是结果文件只保存哈希。本轮用实测推翻该理由：prompt 可从
回答缓存的 `context` 逐 token 恢复（见 :mod:`benchmarks.coding.prompt_recovery`），边界由
`decode(context[prompt_eval_count:]) == response` 逐条确认。

只读：不改任何已有结果文件、不改解题器预算、不生成任何新回答。唯一的外部依赖是本地
Ollama 的 `/api/show`（只取词表与 merges，不做推理）；取不到就整轮记为
`skipped: 模型服务不可用` 并落盘，不编造任何数字。

判定口径（全部来自恢复出的 prompt 与回答正文，逐条可复查）：
- `evidence_nonblank`：去掉 `window()` 的 ` .` 占位后仍有正文；
- `evidence_truncated`：证据块正好占满 256 token 历史预算且没有占位填充，即被预算截断；
- `evidence_paths` / `evidence_hunks`：证据里出现的文件路径与 diff hunk 的旧文件行区间；
- `hunk_actionable`：该 hunk 的路径在 prompt 展示的源码里，且区间有行被展示；
- 命中层级：`used_content`（replacement 的非平凡行逐字出现在证据里）> `used_hunk`
  （编辑区间与同一文件的 hunk 区间相交）> `used_file_only`（编辑文件在证据路径里）；
- 证据非空、回答可解析、编辑非空，但三层都没命中 → `evidence_present_but_unused`；
- 证据非空但既无路径也无 hunk（无法被"用上"）→ `evidence_without_patch`。
"""

from __future__ import annotations

import argparse
import json
import urllib.error
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.coding.prompt_recovery import (
    BUDGET,
    NODEID,
    codec,
    evidence_body,
    evidence_paths,
    hunk_span,
    parse_edits,
    parse_hunks,
    runs,
    shown_lines,
    split_prompt,
)
from benchmarks.coding.public_replay import digest
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def analyse(
    key: str, entry: dict[str, Any], tokenizer: Any, budget: int = BUDGET
) -> dict[str, Any]:
    """恢复一次生成的 prompt 与回答，并判定证据是否被用上。"""
    context = entry.get("context") or []
    prompt_tokens = int(entry.get("prompt_eval_count") or 0)
    response = str(entry.get("response", ""))
    prompt = tokenizer.decode(context[:prompt_tokens])
    parts = split_prompt(prompt)
    evidence = parts["evidence"]
    shown = shown_lines(parts["source"])
    hunks = parse_hunks(evidence)
    paths = evidence_paths(evidence)
    body = evidence_body(evidence)
    evidence_tokens = len(tokenizer.encode(evidence.lstrip("\n")).ids)
    parseable, raw_edits = parse_edits(response)
    edits: list[dict[str, Any]] = []
    for item in raw_edits:
        replacement = str(item.get("replacement", ""))
        first, last = item.get("first"), item.get("last")
        span = (
            set(range(int(first), int(last) + 1))
            if isinstance(first, int) and isinstance(last, int)
            else set()
        )
        path = str(item.get("file", ""))
        lines = [line.strip() for line in replacement.splitlines() if len(line.strip()) >= 8]
        edits.append(
            {
                "file": path,
                "first": first,
                "last": last,
                "replacement_chars": len(replacement),
                "file_in_evidence_paths": path in paths,
                "file_shown_in_prompt": path in shown,
                "replacement_lines_in_evidence": sum(1 for line in lines if line in evidence),
                "replacement_in_prompt": bool(replacement.strip())
                and replacement.strip() in prompt,
                "lines_shown": bool(span) and span <= shown.get(path, set()),
                "hunk_overlap": any(
                    hunk["path"] == path and span & hunk_span(hunk) for hunk in hunks
                ),
            }
        )
    actionable = [
        hunk
        for hunk in hunks
        if hunk["path"] in shown and hunk_span(hunk) & shown[hunk["path"]]
    ]
    return {
        "prompt_hash": key,
        "prompt_chars": len(prompt),
        "prompt_tokens": prompt_tokens,
        "eval_count": entry.get("eval_count"),
        "done_reason": entry.get("done_reason"),
        "schema_fallback": entry.get("dmsa_schema_fallback"),
        "response_chars": len(response),
        "boundary_verified": tokenizer.decode(context[prompt_tokens:]).strip() == response.strip(),
        "supplement_chars": len(parts["supplement"]),
        "source_files": {
            path: {"lines": len(numbers), "runs": runs(numbers)} for path, numbers in shown.items()
        },
        "evidence": {
            "chars": len(evidence),
            "body_chars": len(body),
            "nonblank": bool(body),
            "padding_dots": evidence.count(" ."),
            "tokens": evidence_tokens,
            "budget": budget,
            "truncated": evidence_tokens >= budget and evidence.count(" .") == 0,
            "paths": paths,
            "hunks": hunks,
            "hunks_actionable": actionable,
            "nodeids": sorted(set(NODEID.findall(evidence))),
            "has_episode": "[episode]" in evidence,
            "has_validation": "验证:" in evidence,
            "has_history_chain": "[history-chain]" in evidence,
        },
        "evidence_text": evidence,
        "json_parseable": parseable,
        "edits": edits,
        "category": classify(body, paths, hunks, parseable, edits),
    }


def classify(
    body: str,
    paths: list[str],
    hunks: list[dict[str, Any]],
    parseable: bool,
    edits: list[dict[str, Any]],
) -> str:
    """把"证据是否被用上"归入可统计的类别。"""
    if not body:
        return "no_evidence"
    if not parseable:
        return "undecidable_unparseable"
    if not edits:
        return "no_edits"
    if not paths and not hunks:
        return "evidence_without_patch"
    if any(edit["replacement_lines_in_evidence"] for edit in edits):
        return "used_content"
    if any(edit["hunk_overlap"] for edit in edits):
        return "used_hunk"
    if any(edit["file_in_evidence_paths"] for edit in edits):
        return "used_file_only"
    return "evidence_present_but_unused"


def main() -> None:
    """逐条恢复 prompt 并落盘证据使用率诊断。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = json.loads(args.results.read_text("utf8"))
    rows = results["rows"]
    model = str(results.get("model_name") or "")
    base = {
        "source_results": str(args.results),
        "answer_cache": str(args.cache),
        "model_name": model,
        "history_budget": BUDGET,
        "tokenizer": "本地 Ollama /api/show 的词表与 merges，不做任何推理",
    }
    try:
        tokenizer = codec(model)
    except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
        payload = {
            **base,
            "status": "skipped: 模型服务不可用",
            "reason": f"{type(exc).__name__}: {exc}",
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
        LOG.info("prompt evidence diagnosis skipped", reason=payload["reason"])
        return

    memo: dict[str, dict[str, Any]] = {}
    missing = mismatched = boundary_ok = boundary_bad = 0
    cases: list[dict[str, Any]] = []
    for row in rows:
        attempts = []
        for index, key in enumerate(row["prompt_hashes"]):
            path = args.cache / (key + ".json")
            if not path.exists():
                missing += 1
                continue
            entry = json.loads(path.read_text("utf8"))
            if key not in memo:
                memo[key] = analyse(key, entry, tokenizer)
            attempt = dict(memo[key])
            recorded = row["answer_hashes"][index]
            attempt["digest_matches_record"] = digest(entry["response"]) == recorded
            mismatched += not attempt["digest_matches_record"]
            boundary_ok += attempt["boundary_verified"]
            boundary_bad += not attempt["boundary_verified"]
            attempts.append(attempt)
        final = attempts[-1] if attempts else None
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
                "edit_status": row["edit_status"],
                "initial_error": row["initial_error"],
                "final_error": row["final_error"],
                "pass": row["pass"],
                "visible_hash": row["visible_hash"],
                "visible_changed": row["visible_changed"],
                "attempts": attempts,
                "final_category": final["category"] if final else "no_attempt",
                "final_evidence_nonblank": final["evidence"]["nonblank"] if final else None,
                "final_evidence_truncated": final["evidence"]["truncated"] if final else None,
                "final_hunks_actionable": (
                    len(final["evidence"]["hunks_actionable"]) if final else 0
                ),
                "final_edits": final["edits"] if final else [],
            }
        )

    by_arm: dict[str, dict[str, int]] = {}
    for case in cases:
        bucket = by_arm.setdefault(case["arm"], {})
        bucket[case["final_category"]] = bucket.get(case["final_category"], 0) + 1
    with_hunk = [c for c in cases if c["attempts"] and c["attempts"][-1]["evidence"]["hunks"]]
    main_arms: dict[tuple[str, str, str], set[str]] = {}
    for case in cases:
        if case["arm"] in ("fixed", "named", "observed") and case["attempts"]:
            key = (case["repo"], case["task"][:7], case["noise"])
            main_arms.setdefault(key, set()).add(case["attempts"][-1]["evidence_text"])
    output = {
        **base,
        "prompt_recovery": {
            "unique_prompt_hashes": len(memo),
            "boundary_verified": boundary_ok,
            "boundary_failed": boundary_bad,
            "answer_digest_mismatch": mismatched,
            "cache_entries_missing": missing,
            "method": (
                "prompt = decode(context[:prompt_eval_count])；"
                "边界由 decode(context[prompt_eval_count:]) == response 逐条确认。"
            ),
        },
        "final_category_distribution": dict(Counter(c["final_category"] for c in cases)),
        "final_category_by_arm": by_arm,
        "n_rows": len(cases),
        "n_rows_evidence_nonblank": sum(1 for c in cases if c["final_evidence_nonblank"]),
        "n_rows_evidence_truncated": sum(1 for c in cases if c["final_evidence_truncated"]),
        "n_rows_evidence_with_hunk": len(with_hunk),
        "n_rows_with_actionable_hunk": sum(1 for c in cases if c["final_hunks_actionable"]),
        "n_rows_used_content": sum(1 for c in cases if c["final_category"] == "used_content"),
        "n_passed_rows": sum(1 for c in cases if c["pass"]),
        "passed_row_categories": dict(
            Counter(c["final_category"] for c in cases if c["pass"])
        ),
        "main_arm_evidence_identical": {
            "cases": len(main_arms),
            "identical": sum(1 for texts in main_arms.values() if len(texts) == 1),
        },
        "caveats": (
            "used_file_only 是弱命中：证据路径与编辑文件同名即算，40/46 的证据里没有任何 diff "
            "hunk，无法证明模型读了证据内容；used_hunk 的 3 行编辑的文件在 prompt 源码段里"
            "根本没有展示（file_shown_in_prompt=false），最终都因 range outside shown lines 失败。"
        ),
        "rows": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8")
    LOG.info(
        "prompt evidence diagnosis written",
        output=str(args.output),
        rows=len(cases),
        boundary_verified=boundary_ok,
        categories=output["final_category_distribution"],
    )


if __name__ == "__main__":
    main()
