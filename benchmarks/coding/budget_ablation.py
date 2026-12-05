"""在冻结输入上实测首轮输出预算与证据预算的隔离臂，并给出与自洽基线的配对对比。

为什么需要自洽基线：本地模型在 2026-12-05 23:45 被重建（指纹 c6eae078 → cf3a8117），历史回答
无法逐字复现；同时同一 prompt 重复生成会因 Ollama 前缀缓存状态而分歧（见
:mod:`benchmarks.coding.generation_determinism`）。因此本模块不与
``benchmarks/results/public-frozen-fresh.json`` 的数字混用：每个臂都在同一模型、同一 flush 策略下
重新生成，基线臂 ``base``（证据 256 / 首轮 256）就是本轮的对照。

只读历史输入（``public-chain-repair.json``、``public-chain-confirmation.json`` 与两个实验目录），
不写任何已有结果文件；新回答写进本模块指定的实验目录。历史 plan 的指纹用历史模型字符串重算来
验证输入未变。
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.chain_trials import _http
from benchmarks.coding.frozen_ablation import (
    FACTORIAL,
    POLICIES,
    RESULTS,
    build_plan,
    frozen_reads,
    load,
    parents,
)
from benchmarks.coding.generation_determinism import NUM_CTX, flush, model_state
from benchmarks.coding.prompt_evidence_usage import analyse
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET, codec, digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
ARMS: dict[str, tuple[int, int]] = {
    "base": (BUDGET, 256),
    "out512": (BUDGET, 512),
    "out768": (BUDGET, 768),
    "ev512": (512, 256),
    "ev768": (768, 256),
    "ev512_out512": (512, 512),
    "ev768_out512": (768, 512),
}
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
    payload = {
        "project": item["project"],
        "task": item["task"],
        "noise": item["noise"],
        "raw": raw,
        "raw_tokens": len(tokenizer.encode(raw).ids),
        "window256_digest": digest(window_at(tokenizer, raw, BUDGET)),
        "historical_visible_hash": expected,
        "reproduces_history": digest(window_at(tokenizer, raw, BUDGET)) == expected,
        "add_ms": add_ms,
        "search_ms": search_ms,
    }
    write(path, payload)
    return payload


def receipt_path(exp: Path, item: dict[str, Any], arm: str, repeat: int) -> Path:
    """单个臂、单个重复的回执路径。"""
    name = f"{item['project']}-{item['task'][:7]}"
    return exp / "receipts" / name / item["noise"] / f"{arm}-r{repeat}.json"


def execute(
    item: dict[str, Any],
    labs: list[Path],
    tokenizer: Any,
    model: str,
    exp: Path,
    arm: str,
    repeat: int,
    flush_mode: str,
) -> dict[str, Any]:
    """跑一个臂的一次重复：重建提示窗口、生成、应用编辑并按需判分。"""
    evidence_budget, first_limit = ARMS[arm]
    repo, case, _ = item_inputs(item, labs)
    raw = raw_evidence(item, labs, tokenizer, exp)["raw"]
    evidence = window_at(tokenizer, raw, evidence_budget)
    cache = exp / "cache" / f"r{repeat}"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, case["revision"], root)
        reads = frozen_reads(root, item["previous_points"])
        if flush_mode:
            tag = f"{item['project']}-{item['task'][:7]}-{item['noise']}-{arm}-r{repeat}"
            flush(tag, flush_mode)
        result = solve(
            root,
            case["query"],
            item["project"],
            evidence,
            model,
            cache,
            extra=reads[0],
            second=reads[1],
            read_window=lambda text: read_window(tokenizer, text),
            repair=True,
            first_limit=first_limit,
        )
        judged = result["edit_status"] == "edited"
        code, detail = judge(repo, case, root, result["edit_status"]) if judged else (None, "")
        old_exit = None
        if judged and code == 0:
            with tempfile.TemporaryDirectory() as old_tmp:
                old_root = Path(old_tmp)
                checkout(repo, case["revision"], old_root)
                nodes = parents(repo, case, old_root)
                if nodes:
                    old_exit = independent_tests(repo, case["revision"], root, nodes)[0]
    attempts = []
    for key in result["prompt_hashes"]:
        entry = json.loads((cache / (key + ".json")).read_text("utf8"))
        report = analyse(key, entry, tokenizer, evidence_budget)
        attempts.append(
            {
                "prompt_hash": key,
                "prompt_tokens": report["prompt_tokens"],
                "eval_count": report["eval_count"],
                "done_reason": report["done_reason"],
                "prompt_truncated": int(report["prompt_tokens"] or 0) >= NUM_CTX,
                "evidence_tokens": report["evidence"]["tokens"],
                "evidence_truncated": report["evidence"]["truncated"],
                "hunks": len(report["evidence"]["hunks"]),
                "hunks_actionable": len(report["evidence"]["hunks_actionable"]),
                "category": report["category"],
                "edits": report["edits"],
            }
        )
    return {
        "project": item["project"],
        "task": item["task"],
        "noise": item["noise"],
        "split": item["split"],
        "arm": arm,
        "repeat": repeat,
        "evidence_budget": evidence_budget,
        "first_limit": first_limit,
        "flush": flush_mode,
        "model": model,
        "evidence_digest": digest(evidence),
        "first_complete": result["first_complete"],
        "final_complete": result["final_complete"],
        "initial_status": result["initial_status"],
        "initial_error": result["initial_error"],
        "edit_status": result["edit_status"],
        "final_error": result["final_error"],
        "input_tokens": result["input_tokens"],
        "output_tokens": result["output_tokens"],
        "judged": judged,
        "test_exit": code,
        "unscorable": code not in (None, 0, 1),
        "old_exit": old_exit,
        "pass": bool(judged and code == 0 and old_exit in (0, None)),
        "attempts": attempts,
        "test_log": detail[-600:],
    }


def main() -> None:
    """按命令行跑完选定臂，再把全部回执汇总成一份结果文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("confirmation", type=Path)
    parser.add_argument("experiment", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arms", default="base,out512,out768,ev512,ev768")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--items", choices=("factorial", "all"), default="factorial")
    parser.add_argument("--flush", choices=("", "short", "deep"), default="deep")
    parser.add_argument("--assemble-only", action="store_true")
    args = parser.parse_args()
    labs = [args.pilot.resolve(), args.confirmation.resolve()]
    exp = args.experiment.resolve()
    history = load(HISTORY)
    plan = build_plan(labs, history["model"])
    plan_hash = digest([history["model"], plan, POLICIES, sorted(FACTORIAL)])
    if plan_hash != history["plan_sha256"]:
        raise DMSAError("recomputed plan differs from the historical frozen plan")
    selected = [i for i in plan if args.items == "all" or i["factorial"]]
    arms = [name for name in args.arms.split(",") if name]
    unknown = [name for name in arms if name not in ARMS]
    if unknown:
        raise DMSAError(f"unknown arms: {unknown}")
    model, tokenizer = version(), codec()
    if not args.assemble_only:
        for item in selected:
            for arm in arms:
                for repeat in range(args.repeats):
                    path = receipt_path(exp, item, arm, repeat)
                    if path.exists():
                        continue
                    row = execute(item, labs, tokenizer, model, exp, arm, repeat, args.flush)
                    write(path, row)
                    LOG.info(
                        "budget arm completed",
                        project=row["project"],
                        task=row["task"][:7],
                        noise=row["noise"],
                        arm=arm,
                        repeat=repeat,
                        edit_status=row["edit_status"],
                        passed=row["pass"],
                    )
    rows = [
        json.loads(path.read_text("utf8"))
        for path in sorted((exp / "receipts").rglob("*.json"))
    ]
    by_arm: dict[str, dict[str, Any]] = {}
    for row in rows:
        bucket = by_arm.setdefault(row["arm"], {"rows": 0, "first_complete": 0})
        bucket["rows"] += 1
        bucket["first_complete"] += int(row["first_complete"])
        bucket["applicable"] = bucket.get("applicable", 0) + int(row["edit_status"] == "edited")
        bucket["passed"] = bucket.get("passed", 0) + int(row["pass"])
        bucket["unscorable"] = bucket.get("unscorable", 0) + int(row["unscorable"])
        bucket["prompt_truncated"] = bucket.get("prompt_truncated", 0) + sum(
            1 for attempt in row["attempts"] if attempt["prompt_truncated"]
        )
        final = row["attempts"][-1] if row["attempts"] else None
        if final:
            bucket.setdefault("categories", {})
            bucket["categories"][final["category"]] = (
                bucket["categories"].get(final["category"], 0) + 1
            )
            bucket["evidence_truncated"] = bucket.get("evidence_truncated", 0) + int(
                final["evidence_truncated"]
            )
    write(
        args.output,
        {
            "purpose": "首轮输出预算与证据预算的隔离臂实测",
            "model": model_state(),
            "model_digest_used": model,
            "num_ctx": NUM_CTX,
            "flush": args.flush,
            "arms": {
                name: {"evidence_budget": evidence, "first_limit": limit}
                for name, (evidence, limit) in ARMS.items()
            },
            "items": args.items,
            "plan_verification": {
                "historical_plan_sha256": history["plan_sha256"],
                "recomputed_plan_sha256": plan_hash,
                "identical": plan_hash == history["plan_sha256"],
            },
            "evidence_reproduction": [
                {
                    "project": item["project"],
                    "task": item["task"][:7],
                    "noise": item["noise"],
                    **{
                        k: raw_evidence(item, labs, tokenizer, exp)[k]
                        for k in ("raw_tokens", "reproduces_history")
                    },
                }
                for item in selected
            ],
            "by_arm": by_arm,
            "rows": rows,
            "caveats": (
                "基线臂 base 在本轮模型下重新生成，不与 public-frozen-fresh.json 的历史数字混用；"
                "judged=false 的行没有跑上游测试，因为补丁未应用时不可能通过。"
            ),
        },
    )
    LOG.info("budget ablation written", output=str(args.output), rows=len(rows))


if __name__ == "__main__":
    main()
