"""12 题机制预试验（goal 提示词 P1-A）的入口: 校验输入 → 跑臂 → 运行清单 → 结果文件.

四组供给（无记忆 / 简单原文检索 / 条件交付规则版 / 主动核验版）在冻结选出的 12 道
开发题、4 个仓上各跑一次首轮求解; 核验组内再按五种检查策略对照。每一行都登记进
:class:`benchmarks.run_manifest.RunManifest`, 落失败模式分布、旧测试保护状态与功劳
台账快照。读数与停机条件见 :mod:`benchmarks.coding.pilot_report`。

入口在花任何模型预算之前先核对两件事: 回执清单里的题与冻结计划逐题一致（题目没有
被换过）, 重算出的各臂证据摘要与准备阶段落盘的一致（自检通过的输入就是送进模型的
输入）。结果文件已存在则拒绝覆盖。全部数字是本地代理指标, ``official_score`` 恒为 null。
"""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

from benchmarks.coding.failure_modes import distribute, other_prefixes
from benchmarks.coding.old_tests import guard_distribution
from benchmarks.coding.pilot_arms import PILOT_ARMS, PilotError
from benchmarks.coding.pilot_execute import first_round_spent, run_rows
from benchmarks.coding.pilot_plan import repo_path
from benchmarks.coding.pilot_prepare import load_items, prepare
from benchmarks.coding.pilot_report import falsifications, paired, stop_conditions, triggered_stops
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import MODEL, version
from benchmarks.run_manifest import RunManifest
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def code_digest() -> str:
    """解题器与供给侧源码的 AST 摘要: 换代码就是新运行。"""
    root = Path(__file__).resolve().parents[2]
    return digest(
        {
            # utf-8-sig: 个别既有文件带 BOM, 直接按 utf-8 读会让 ast.parse 报错。
            path.relative_to(root).as_posix(): ast.dump(ast.parse(path.read_text("utf-8-sig")))
            for path in sorted((root / "benchmarks" / "coding").glob("*.py"))
        }
    )


def check_plan_binding(plan_path: Path, items: list[dict[str, Any]]) -> None:
    """回执清单的题必须与冻结计划逐题一致（仓 / 题 / 历史摘要）, 否则拒绝运行。"""
    plan = json.loads(plan_path.read_text("utf8"))
    frozen = sorted(
        (str(item["case"]["repo"]), str(item["case"]["task"]), str(item["history_hash"]))
        for item in plan["items"]
    )
    actual = sorted(
        (str(item["case"]["repo"]), str(item["case"]["task"]), str(item["history_hash"]))
        for item in items
    )
    if frozen != actual:
        raise PilotError("receipt items differ from the frozen pilot plan; refuse to run")


def check_prepared(exp: Path, tag: str, prepared: dict[str, Any]) -> None:
    """重算的供给摘要必须与已落盘的准备文件一致; 没有落盘过就落盘。"""
    path = exp / f"pilot-prepare-{tag}.json"
    digests = [
        [task["supplies"][arm]["digest"] for arm in sorted(task["supplies"])]
        for task in prepared["tasks"]
    ]
    if path.exists():
        saved = json.loads(path.read_text("utf8"))
        before = [
            [task["supplies"][arm]["digest"] for arm in sorted(task["supplies"])]
            for task in saved["tasks"]
        ]
        if before != digests:
            raise PilotError("recomputed supplies differ from the saved preparation; refuse to run")
        return
    path.write_text(json.dumps(prepared, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def manifest_row(row: dict[str, Any], item: dict[str, Any], model: str) -> dict[str, Any]:
    """把一条回执展开成运行清单的字段契约（五组字段全部落键）。"""
    case = item["case"]
    supply = row.get("supply") or {}
    ledger = supply.get("ledger") or {}
    resolved = bool((row.get("reread") or {}).get("resolved"))
    checks = int(supply.get("n_check_executed") or 0)
    return {
        "repo_family": str(case["repo"]),
        "task_id": str(case["task"]),
        "revision": str(case["revision"]),
        "cutoff": str(case["revision"]),
        "noise": "relevant",
        "seed": 42,
        "solver_digest": model,
        "test_hash": digest(case["nodes"]),
        "arm": str(row["arm"]),
        "source_ids": sorted(ledger.get("stages") or {}),
        "evidence_hash": supply.get("pre_window_digest"),
        "pre_pack_hash": supply.get("pre_window_digest"),
        "visible_hash": row.get("evidence_digest"),
        "prompt_hash": (row.get("prompt_hashes") or [""])[0],
        "valid_at": str(case["revision"]),
        "known_at": max(str(turn["request_id"]) for turn in item["history"]),
        "eligible": bool(supply.get("n_hits")),
        "triggered": bool(checks),
        "tool_action": f"verify:{checks};reread:{'yes' if resolved else 'no'}",
        "judge_version": "public_judge.v1",
        "status": str(row.get("status")),
        "target_exit": row.get("test_exit"),
        "guard_status": row.get("guard_status"),
        "old_exit": row.get("old_exit"),
        "input_tokens": row.get("input_tokens"),
        "output_tokens": row.get("output_tokens"),
        "maintenance_tokens": 0,
        "add_ms": None,
        "search_ms": None,
        "total_ms": None,
        "cache_hit": bool(row.get("cache_hit")),
    }


def build_manifest(
    rows: list[dict[str, Any]], items: list[dict[str, Any]], model: str, arms: list[str]
) -> RunManifest:
    """一个阶段运行的清单: 头 + 逐题行（缺字段、未知保护状态会被拒绝）。"""
    by_task = {(str(item["case"]["repo"]), str(item["case"]["task"])): item for item in items}
    manifest = RunManifest(
        {
            "run_id": f"mechanism-pilot-{model[:12]}-{digest(arms)[:12]}",
            "protocol_version": "pilot-v1",
            "code_digest": code_digest(),
            "dirty_tree_digest": None,
            "dataset_digest": digest([list(key) for key in sorted(by_task)]),
            "split_version": "development-1213",
        }
    )
    for row in rows:
        manifest.add_row(manifest_row(row, by_task[(str(row["repo"]), str(row["task"]))], model))
    return manifest


def group_stats(rows: list[dict[str, Any]]) -> dict[str, int]:
    """一个臂由行重算的执行统计; 前五个字段与结果完整性审计的可派生字段同名同义。"""
    return {
        "executions": len(rows),
        "first_json": sum(1 for row in rows if row.get("first_complete")),
        "final_json": sum(1 for row in rows if row.get("final_complete")),
        "applicable": sum(1 for row in rows if row.get("edit_status") == "edited"),
        "passed": sum(1 for row in rows if row.get("pass")),
        "fresh_first_round": sum(1 for row in rows if row.get("fresh_generations", 0) > 0),
        "cache_hit_rows": sum(1 for row in rows if row.get("cache_hit")),
        "unscorable": sum(1 for row in rows if row.get("unscorable")),
    }


def assemble(
    rows: list[dict[str, Any]],
    prepared: dict[str, Any],
    arms: list[str],
    model: str,
    *,
    exhausted: bool,
    cap: int,
) -> dict[str, Any]:
    """汇总一个阶段的结果: 配对读数、停机条件、三条反证、失败模式与保护状态。

    ``groups`` 逐臂声明可由行重算的执行统计（结果完整性审计据此核对「声明与行一致」）;
    没有行的臂不进 ``groups`` —— 声明了一个没跑的臂等于虚报 —— 单列在 ``arms_not_run``。
    """
    summary = paired(rows)
    stops = stop_conditions(rows)
    retries = sum(1 for row in rows if len(row.get("prompt_hashes") or []) > 1)
    ledger = {}
    for arm in arms:
        mine = [row for row in rows if row["arm"] == arm]
        if not mine:
            continue
        per_stage: dict[str, int] = {}
        for row in mine:
            for stage, count in (
                ((row.get("supply") or {}).get("ledger") or {}).get("per_stage", {}).items()
            ):
                per_stage[stage] = per_stage.get(stage, 0) + int(count)
        ledger[arm] = per_stage
    return {
        "official_score": None,
        "purpose": "12 题机制预试验（选题一与选题三; goal 提示词 P1-A）",
        "model": model,
        "model_name": MODEL,
        "arms": arms,
        "arms_not_run": [arm for arm in arms if arm not in ledger],
        "groups": {arm: group_stats([row for row in rows if row["arm"] == arm]) for arm in ledger},
        "n_tasks": prepared["n_tasks"],
        "repos": sorted({str(task["repo"]) for task in prepared["tasks"]}),
        "budget": {
            "max_first_round": cap,
            "first_round_generations": first_round_spent(rows),
            "rows_with_retries": retries,
            "cache_hit_rows": sum(1 for row in rows if row.get("cache_hit")),
            "budget_exhausted": exhausted,
        },
        "by_arm": summary,
        "stop_conditions": stops,
        "triggered_stops": triggered_stops(stops),
        "falsifications": falsifications(summary, stops, int(prepared["contrast"]["rules_vs_raw"])),
        "failure_modes": distribute(rows),
        "failure_modes_other_prefixes": other_prefixes(rows),
        "old_test_guard": guard_distribution(rows),
        "ledger_per_stage": ledger,
        "supply_contrast": prepared["contrast"],
        "cutoff_visibility": prepared["visibility"]["counts"],
        "memory": prepared["memory"],
        "caveats": (
            "12 题只判断实验是否可行, 不做显著性主张; raw / rules / verify_never 在 256 token "
            "证据窗口下可见正文逐字相同, 生成缓存会复用同一回答; 核验臂比其他臂多一次"
            "有出处的补读（同一补读额度）; 本地代理指标。"
        ),
        "rows": rows,
    }


def main() -> None:
    """按命令行校验输入、跑选定臂、落运行清单与结果文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exp", type=Path, required=True, help="实验目录（新文件只增不改）")
    parser.add_argument("--receipts", type=Path, required=True, help="history_receipts 的输出")
    parser.add_argument("--plan", type=Path, required=True, help="冻结的预试验计划")
    parser.add_argument("--lab", type=Path, action="append", required=True)
    parser.add_argument("--tag", default="1213")
    parser.add_argument("--arms", required=True, help="逗号分隔的臂名（pilot_arms.PILOT_ARMS）")
    parser.add_argument("--max-first-round", type=int, default=84)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise PilotError(f"refuse to overwrite existing result: {args.output}")
    arms = [name for name in args.arms.split(",") if name]
    unknown = [name for name in arms if name not in PILOT_ARMS]
    if unknown:
        raise PilotError(f"unknown pilot arms: {unknown}")
    exp, labs = args.exp.resolve(), [lab.resolve() for lab in args.lab]
    items = load_items(args.receipts.resolve())
    check_plan_binding(args.plan.resolve(), items)
    tokenizer, model = codec(), version()
    texts: dict[tuple[int, str], str] = {}
    prepared = prepare(
        exp, args.receipts.resolve(), labs, tokenizer=tokenizer, tag=args.tag, texts=texts
    )
    check_prepared(exp, args.tag, prepared)
    repos = {name: repo_path(labs, name) for name in {t["repo"] for t in prepared["tasks"]}}
    rows, exhausted = run_rows(
        items,
        prepared["tasks"],
        repos,
        texts,
        arms,
        model=model,
        tokenizer=tokenizer,
        exp=exp,
        max_first_round=args.max_first_round,
    )
    payload = assemble(rows, prepared, arms, model, exhausted=exhausted, cap=args.max_first_round)
    manifest = build_manifest(rows, items, model, arms)
    manifest.save(exp / f"{args.output.stem}.manifest.json")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "mechanism pilot written",
        output=str(args.output),
        rows=len(rows),
        stops=payload["triggered_stops"],
        spent=payload["budget"]["first_round_generations"],
    )


if __name__ == "__main__":
    main()
