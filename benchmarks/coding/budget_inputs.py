"""预算消融的输入侧：冻结题目、历史回合、原始证据窗口与回执路径。

与 :mod:`benchmarks.coding.budget_ablation` 分开是为了把「重建输入」与「跑臂并汇总」两件事
分开；本模块不做任何生成，也不写结果文件，只在实验目录下缓存重建出来的原始证据。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.chain_trials import _http
from benchmarks.coding.frozen_ablation import RESULTS, load
from benchmarks.coding.public_replay import BUDGET, digest
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError

HISTORY = RESULTS / "public-frozen-fresh.json"


def window_at(tokenizer: Any, text: str, budget: int) -> str:
    """截断到 budget 个 token，再按历史口径用占位补齐到恰好 budget 个 token。"""
    ids = tokenizer.encode(text).ids
    body = text if len(ids) <= budget else tokenizer.decode(ids[:budget]).rstrip("\ufffd")
    size = len(tokenizer.encode(body).ids)
    if size > budget:
        raise DMSAError("evidence window exceeded its budget")
    padded = body + "\n" + " ." * max(0, budget - len(tokenizer.encode(body + "\n").ids))
    for candidate in (padded, body + " ." * (budget - size)):
        if candidate.startswith(body) and len(tokenizer.encode(candidate).ids) == budget:
            return candidate
    raise DMSAError("could not pad evidence without changing the visible text")


def item_inputs(item: dict[str, Any], labs: list[Path]) -> tuple[Path, dict[str, Any], list[dict]]:
    """取回某道题的仓库、冻结题面与历史回合。"""
    lab = labs[int(item["split"] == "holdout")]
    repo = lab / "sources" / item["project"]
    name = repo.name + "-" + item["task"][:7] + ".json"
    case = load(lab / "verified" / name)
    good, bad = load(lab / "history" / name)
    turns = sorted(good + (bad if item["noise"] == "noisy" else []), key=lambda t: -t["order"])
    if digest(turns) != item["history_hash"] or case["nodes"] != item["tests"]:
        raise DMSAError("frozen inputs changed during the budget ablation")
    return repo, case, turns


def raw_evidence(
    item: dict[str, Any], labs: list[Path], tokenizer: Any, exp: Path
) -> dict[str, Any]:
    """重建一次检索证据，并核对 256 预算下的窗口是否与历史逐字一致。"""
    path = exp / "evidence" / f"{item['project']}-{item['task'][:7]}-{item['noise']}.json"
    if path.exists():
        return json.loads(path.read_text("utf8"))
    _, case, turns = item_inputs(item, labs)
    with tempfile.TemporaryDirectory() as tmp:
        raw, add_ms, search_ms = _http(turns, case, 1, Path(tmp))
    history = load(HISTORY)
    expected = next(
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
    window = window_at(tokenizer, raw, BUDGET)
    payload = {
        "project": item["project"],
        "task": item["task"],
        "noise": item["noise"],
        "raw": raw,
        "raw_tokens": len(tokenizer.encode(raw).ids),
        "window256_digest": digest(window),
        "historical_visible_hash": expected,
        "reproduces_history": digest(window) == expected,
        "add_ms": add_ms,
        "search_ms": search_ms,
    }
    write(path, payload)
    return payload


def receipt_path(exp: Path, item: dict[str, Any], arm: str, repeat: int) -> Path:
    """单个臂、单个重复的回执路径。"""
    name = f"{item['project']}-{item['task'][:7]}"
    return exp / "receipts" / name / item["noise"] / f"{arm}-r{repeat}.json"
