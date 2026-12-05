"""量化「验证绑定放宽档」对检索证据的影响：同一冻结输入在严格档与放宽档下的证据对比。

为什么需要它：``adapters.verification.verdicts`` 改成按 ``match_rank`` 取最高档之后，写入路径生成的
验证事件与经验卡会变，检索出来的证据文本随之变化。本模块对每道冻结题分别在两档下重放一次
``/add`` + ``/search``，记录原始证据的指纹、token 数、是否逐字复现历史 ``visible_hash``，以及两档
之间是否发生变化。严格档用与 ``attribution_audit --strict`` 相同的 ``match_rank`` 补丁实现，
不改动任何源码默认值，也不改任何既有结果文件。
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.budget_inputs import HISTORY, item_inputs, window_at
from benchmarks.coding.chain_http import _http
from benchmarks.coding.frozen_ablation import build_plan, load
from benchmarks.coding.public_replay import BUDGET, codec, digest
from dmsa.memory.adapters import code, verification
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
ARMS = ("strict", "relaxed")
EPISODE_PREFIX = "[episode]"


def _strict_rank(test: str, path: str) -> int:
    """严格档：只认测试文件名与被改模块对应，其余一律 0。"""
    return 2 if code.matches_test(test, path) else 0


def _retrieve(item: dict[str, Any], labs: list[Path], arm: str) -> str:
    """在指定档位下重放一次检索，返回拼接后的原始证据文本。"""
    _, case, turns = item_inputs(item, labs)
    original = verification.match_rank
    if arm == "strict":
        verification.match_rank = _strict_rank
    try:
        with tempfile.TemporaryDirectory() as tmp:
            raw, _, _ = _http(turns, case, 1, Path(tmp))
    finally:
        verification.match_rank = original
    return raw


def _historical_hash(item: dict[str, Any], history: dict[str, Any]) -> str | None:
    """历史冻结运行里同一题同一噪声的 256 预算可见窗口指纹。"""
    return next(
        (
            row["visible_hash"]
            for row in history["rows"]
            if row["arm"] == "fixed"
            and row["repo"] == item["project"]
            and row["task"] == item["task"]
            and row["noise"] == item["noise"]
        ),
        None,
    )


def _side(
    item: dict[str, Any],
    labs: list[Path],
    tokenizer: Any,
    arm: str,
    expected: str | None,
) -> dict[str, Any]:
    """单档结果：证据指纹、token、窗口指纹、是否复现历史与结构计数。"""
    raw = _retrieve(item, labs, arm)
    window = window_at(tokenizer, raw, BUDGET)
    lines = raw.splitlines()
    return {
        "arm": arm,
        "raw_digest": digest(raw),
        "raw_tokens": len(tokenizer.encode(raw).ids),
        "raw_chars": len(raw),
        "window256_digest": digest(window),
        "reproduces_history": digest(window) == expected,
        "episode_lines": sum(1 for line in lines if line.startswith(EPISODE_PREFIX)),
        "anchor_lines": sum(1 for line in lines if line.startswith("[anchors]")),
        "head": lines[1][:120] if len(lines) > 1 else "",
    }


def measure(
    item: dict[str, Any],
    labs: list[Path],
    tokenizer: Any,
    history: dict[str, Any],
) -> dict[str, Any]:
    """同一题在两档下各重放一次，并给出是否变化与 token 差。"""
    expected = _historical_hash(item, history)
    sides = {arm: _side(item, labs, tokenizer, arm, expected) for arm in ARMS}
    strict, relaxed = sides["strict"], sides["relaxed"]
    return {
        "project": item["project"],
        "task": item["task"],
        "noise": item["noise"],
        "split": item["split"],
        "factorial": bool(item["factorial"]),
        "historical_visible_hash": expected,
        "changed": strict["raw_digest"] != relaxed["raw_digest"],
        "window_changed": strict["window256_digest"] != relaxed["window256_digest"],
        "token_delta": relaxed["raw_tokens"] - strict["raw_tokens"],
        "sides": sides,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """按全部题与因子题分别汇总变化条数、复现历史条数与 token 差。"""
    out: dict[str, Any] = {}
    for label, subset in (("all", rows), ("factorial", [row for row in rows if row["factorial"]])):
        out[label] = {
            "items": len(subset),
            "changed": sum(int(row["changed"]) for row in subset),
            "window_changed": sum(int(row["window_changed"]) for row in subset),
            "strict_reproduces_history": sum(
                int(row["sides"]["strict"]["reproduces_history"]) for row in subset
            ),
            "relaxed_reproduces_history": sum(
                int(row["sides"]["relaxed"]["reproduces_history"]) for row in subset
            ),
            "token_delta_total": sum(row["token_delta"] for row in subset),
            "changed_keys": [
                [row["project"], row["task"][:7], row["noise"]] for row in subset if row["changed"]
            ],
        }
    return out


def reference_check(rows: list[dict[str, Any]], reference: Path) -> dict[str, Any]:
    """把严格档原始证据与某个实验目录缓存的原始证据逐题比对。

    用来确认两件事：检索本身是确定的（同一代码重复重放逐字一致），以及严格档补丁确实等价于
    放宽档落地之前的写入路径。缓存里没有的题不参与比对，如实记为未比对。
    """
    cache = reference / "evidence"
    details = []
    for row in rows:
        path = cache / f"{row['project']}-{row['task'][:7]}-{row['noise']}.json"
        if not path.exists():
            continue
        cached = json.loads(path.read_text("utf8"))
        strict = row["sides"]["strict"]
        identical = strict["raw_digest"] == digest(cached["raw"])
        details.append(
            {
                "project": row["project"],
                "task": row["task"][:7],
                "noise": row["noise"],
                "identical": identical,
                "strict_raw_tokens": strict["raw_tokens"],
                "cached_raw_tokens": cached["raw_tokens"],
            }
        )
    return {
        "reference": str(reference),
        "compared": len(details),
        "identical": sum(int(detail["identical"]) for detail in details),
        "rows": details,
    }


def run(
    output: Path,
    pilot: Path,
    confirmation: Path,
    reference: Path | None = None,
) -> dict[str, Any]:
    """跑完整计划的两档对照并写入新的结果文件。"""
    labs = [pilot.resolve(), confirmation.resolve()]
    history = load(HISTORY)
    plan = build_plan(labs, history["model"])
    tokenizer = codec()
    rows = [measure(item, labs, tokenizer, history) for item in plan]
    payload = {
        "purpose": "验证绑定放宽档对检索证据的影响：严格档 vs 放宽档的同输入对照",
        "scope": "只重放 /add + /search，不生成回答，不改任何既有结果文件，不改源码默认值",
        "strict_implementation": "verification.match_rank 临时替换为只认文件名对应的严格口径",
        "relaxed_implementation": "仓库当前默认实现（按 match_rank 取最高档，含包范围回退）",
        "evidence_budget_for_window": BUDGET,
        "items": len(rows),
        "summary": summarize(rows),
        "rows": rows,
    }
    if reference is not None:
        payload["reference_check"] = reference_check(rows, reference.resolve())
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    LOG.info("evidence relaxation impact written", output=str(output), items=len(rows))
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--confirmation", type=Path, required=True)
    parser.add_argument(
        "--reference-evidence",
        type=Path,
        default=None,
        help="某个实验目录；用它缓存的原始证据核对严格档是否逐字一致",
    )
    args = parser.parse_args()
    run(args.output.resolve(), args.pilot, args.confirmation, args.reference_evidence)
