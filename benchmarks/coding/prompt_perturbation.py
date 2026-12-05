"""量化「提示只差一个尾随换行」对解题结果的影响。

为什么需要它：`base_prune` 臂在 256 证据预算下把 4 条 humanize 通过行全部打成失败，而它的证据
窗口里没有 ``diff`` 块，剔除逻辑本应什么都不删。实际差异只有证据末尾的一个换行符。本模块直接从
回执与回答缓存里取出两个臂的证据段、提示指纹、回答与判分结果，逐题核对差异到底有多大，用来区分
「装包改动造成的差异」与「提示微扰造成的差异」。只读回执与缓存，不生成、不判分、不改既有结果。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.coding.public_replay import codec, digest
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
MARK = "Prior memory (quoted observations):\n"
SUFFIX = "\n/no_think"


def _decode(context: Any, tokenizer: Any) -> str:
    """缓存里的 context 可能是文本或 token id 列表。"""
    if isinstance(context, str):
        return context
    return tokenizer.decode([int(token) for token in context])


def prompt_parts(entry: dict[str, Any], tokenizer: Any) -> dict[str, str]:
    """从一条回答缓存里取出证据段与其后的回答文本。"""
    text = _decode(entry.get("context"), tokenizer)
    start = text.find(MARK)
    if start < 0:
        raise DMSAError("prompt cache entry has no evidence marker")
    tail = text[start + len(MARK) :]
    cut = tail.find(SUFFIX)
    if cut < 0:
        raise DMSAError("prompt cache entry has no /no_think suffix")
    return {"evidence": tail[:cut], "reply": tail[cut + len(SUFFIX) :]}


def _entry(exp: Path, row: dict[str, Any], tokenizer: Any) -> dict[str, str]:
    """取回执首轮 attempt 对应的缓存条目并拆出证据段与回答。"""
    attempts = row.get("attempts") or []
    if not attempts:
        raise DMSAError(f"receipt without attempts: {row['arm']} {row['project']}")
    key = attempts[0]["prompt_hash"]
    matches = sorted((exp / "cache").rglob(key + ".json"))
    if not matches:
        raise DMSAError(f"cache entry not found: {key}")
    return prompt_parts(json.loads(matches[0].read_text("utf8")), tokenizer)


def _load(exp: Path, arm: str) -> dict[tuple[str, str, str, int], dict[str, Any]]:
    """按（题、噪声、重复）索引某个臂的回执。"""
    rows: dict[tuple[str, str, str, int], dict[str, Any]] = {}
    for path in sorted((exp / "receipts").rglob(f"{arm}-r*.json")):
        row = json.loads(path.read_text("utf8"))
        rows[(row["project"], row["task"][:7], row["noise"], int(row["repeat"]))] = row
    if not rows:
        raise DMSAError(f"no receipts for arm: {arm}")
    return rows


def compare(exp: Path, baseline: str, arm: str, tokenizer: Any) -> dict[str, Any]:
    """逐题对比两个臂的证据段、提示指纹、回答与判分结果。"""
    left = _load(exp, baseline)
    right = _load(exp, arm)
    keys = sorted(set(left) & set(right))
    if not keys:
        raise DMSAError(f"no paired keys between {baseline} and {arm}")
    rows = []
    for key in keys:
        base_row, arm_row = left[key], right[key]
        base_parts = _entry(exp, base_row, tokenizer)
        arm_parts = _entry(exp, arm_row, tokenizer)
        base_evidence = base_parts["evidence"]
        arm_evidence = arm_parts["evidence"]
        rows.append(
            {
                "project": key[0],
                "task": key[1],
                "noise": key[2],
                "repeat": key[3],
                "evidence_identical": base_evidence == arm_evidence,
                "evidence_identical_ignoring_trailing_space": base_evidence.rstrip()
                == arm_evidence.rstrip(),
                "evidence_chars": [len(base_evidence), len(arm_evidence)],
                "evidence_digest": [digest(base_evidence), digest(arm_evidence)],
                "prompt_hash_identical": base_row["attempts"][0]["prompt_hash"]
                == arm_row["attempts"][0]["prompt_hash"],
                "reply_identical": base_parts["reply"] == arm_parts["reply"],
                "reply_chars": [len(base_parts["reply"]), len(arm_parts["reply"])],
                "baseline": {
                    "edit_status": base_row["edit_status"],
                    "test_exit": base_row["test_exit"],
                    "pass": bool(base_row["pass"]),
                    "output_tokens": base_row["output_tokens"],
                },
                "arm": {
                    "edit_status": arm_row["edit_status"],
                    "test_exit": arm_row["test_exit"],
                    "pass": bool(arm_row["pass"]),
                    "output_tokens": arm_row["output_tokens"],
                },
                "pass_changed": bool(base_row["pass"]) != bool(arm_row["pass"]),
                "test_log_tail": (
                    arm_row["test_log"][-200:]
                    if bool(base_row["pass"]) != bool(arm_row["pass"])
                    else ""
                ),
            }
        )
    return {
        "baseline": baseline,
        "arm": arm,
        "paired_keys": len(keys),
        "evidence_identical": sum(int(row["evidence_identical"]) for row in rows),
        "evidence_identical_ignoring_trailing_space": sum(
            int(row["evidence_identical_ignoring_trailing_space"]) for row in rows
        ),
        "prompt_hash_identical": sum(int(row["prompt_hash_identical"]) for row in rows),
        "reply_identical": sum(int(row["reply_identical"]) for row in rows),
        "pass_changed": [row for row in rows if row["pass_changed"]],
        "rows": rows,
    }


def run(output: Path, experiment: Path, baseline: str, arms: list[str]) -> dict[str, Any]:
    """对每个臂给出与基线的提示差异与结果差异，并写入新的结果文件。"""
    tokenizer = codec()
    payload = {
        "purpose": "区分装包改动造成的差异与提示微扰造成的差异",
        "scope": "只读回执与回答缓存；不生成、不判分、不改任何既有结果文件",
        "experiment": str(experiment),
        "baseline": baseline,
        "arms": arms,
        "comparisons": [compare(experiment, baseline, arm, tokenizer) for arm in arms],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    LOG.info("prompt perturbation written", output=str(output), arms=arms)
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--arms", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    arms = [name for name in args.arms.split(",") if name]
    if not arms:
        raise DMSAError("no arms given")
    run(args.output.resolve(), args.experiment.resolve(), args.baseline, arms)
