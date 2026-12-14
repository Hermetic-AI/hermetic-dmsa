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

from benchmarks.coding.budget_arms import ARMS, describe, perturb, unknown_arms
from benchmarks.coding.budget_contract import (
    describe_contract,
    precheck_arms,
    raise_if_invalid,
)
from benchmarks.coding.budget_inputs import (
    HISTORY,
    item_inputs,
    raw_evidence,
    receipt_path,
    window_at,
)
from benchmarks.coding.budget_summary import summarize
from benchmarks.coding.failure_modes import distribute, other_prefixes
from benchmarks.coding.frozen_ablation import (
    FACTORIAL,
    POLICIES,
    build_plan,
    frozen_reads,
    load,
    parents,
)
from benchmarks.coding.generation_determinism import NUM_CTX, flush, model_state
from benchmarks.coding.old_tests import NOT_RUN, guard_after_target_pass, guard_distribution
from benchmarks.coding.prompt_evidence_usage import analyse
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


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
    evidence_budget, first_limit, evidence_mode, perturbation = ARMS[arm]
    repo, case, _ = item_inputs(item, labs)
    raw = raw_evidence(item, labs, tokenizer, exp)["raw"]
    evidence = window_at(tokenizer, raw, evidence_budget)
    perturbed = perturb(perturbation, evidence)
    cache = exp / "cache" / f"r{repeat}"
    base = {
        "project": item["project"],
        "task": item["task"],
        "noise": item["noise"],
        "split": item["split"],
        "arm": arm,
        "repeat": repeat,
        "evidence_budget": evidence_budget,
        "first_limit": first_limit,
        "evidence_mode": evidence_mode,
        "perturbation": perturbation,
        "flush": flush_mode,
        "model": model,
        "evidence_digest": digest(evidence),
        "perturbed_evidence_digest": digest(perturbed),
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, case["revision"], root)
        reads = frozen_reads(root, item["previous_points"])
        if flush_mode:
            tag = f"{item['project']}-{item['task'][:7]}-{item['noise']}-{arm}-r{repeat}"
            flush(tag, flush_mode)
        try:
            result = solve(
                root,
                case["query"],
                item["project"],
                perturbed,
                model,
                cache,
                extra=reads[0],
                second=reads[1],
                read_window=lambda text: read_window(tokenizer, text),
                repair=True,
                first_limit=first_limit,
                evidence_mode=evidence_mode,
            )
        except DMSAError as exc:
            # Ollama 在 schema 约束 + 长提示 + 长输出时会返回 done=false 且没有 usage 统计的载荷，
            # 重试无效（实测三次都一样），如实记一行而不是让整轮崩掉。
            return {
                **base,
                "status": "incomplete_generation",
                "error": str(exc),
                "first_complete": False,
                "final_complete": False,
                "initial_status": "incomplete_generation",
                "initial_error": str(exc),
                "edit_status": "incomplete_generation",
                "final_error": str(exc),
                "input_tokens": 0,
                "output_tokens": 0,
                "judged": False,
                "test_exit": None,
                "unscorable": False,
                "old_exit": None,
                "guard_status": NOT_RUN,
                "pass": False,
                "attempts": [],
                "test_log": "",
            }
        judged = result["edit_status"] == "edited"
        code, detail = judge(repo, case, root, result["edit_status"]) if judged else (None, "")
        old_exit = None
        guard_audit: dict[str, int] = {}
        guard = NOT_RUN
        if judged and code == 0:
            with tempfile.TemporaryDirectory() as old_tmp:
                old_root = Path(old_tmp)
                checkout(repo, case["revision"], old_root)
                nodes = parents(repo, case, old_root, guard_audit)
                if nodes:
                    old_exit = independent_tests(repo, case["revision"], root, nodes)[0]
                guard = guard_after_target_pass(guard_audit, old_exit)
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
                "schema_fallback": report["schema_fallback"],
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
        **base,
        "status": "ok",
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
        "guard_status": guard,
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
    unknown = unknown_arms(arms)
    if unknown:
        raise DMSAError(f"unknown arms: {unknown}")
    # 预算预检: 注册档位与解题器契约的错配必须在消耗模型预算前暴露,
    # 任何违反都阻断本轮运行并保留失败清单.
    raise_if_invalid(precheck_arms(arms, ARMS))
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
    by_arm = summarize(rows)
    write(
        args.output,
        {
            "purpose": "首轮输出预算与证据预算的隔离臂实测",
            "model": model_state(),
            "model_digest_used": model,
            "num_ctx": NUM_CTX,
            "flush": args.flush,
            "arms": describe(),
            "budget_contract": describe_contract(),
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
            "failure_modes": distribute(rows),
            "failure_modes_other_prefixes": other_prefixes(rows),
            # 旧测试为空的来历分开显示（方案 §2.6）: 确无保护测试 / 未运行 / 环境异常.
            "old_test_guard": guard_distribution(rows),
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
