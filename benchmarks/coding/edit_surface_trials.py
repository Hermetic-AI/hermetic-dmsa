"""编辑表示对照：语句菜单与 SEARCH/REPLACE 块在冻结 factorial 子集上的配对实测。

立项依据见 ``docs/design/edit-surface-redesign-1212.md``；gold 可表达性上限由
:mod:`benchmarks.coding.edit_surface_oracle` 提供，必须先于模型预算确认。
只读冻结输入与既有结果文件，不写任何已有产物；新回答写进本模块指定的实验目录，
结果落盘新 JSON（产物无 ``official_score`` 字段、本地代理指标，沿 1208-8b 口径）。

证据窗口复用 ``.experiments/budget-ablation-1212-32b/evidence/`` 的缓存（与 32B 配对批
逐字同输入）；缺文件时由 :func:`benchmarks.coding.budget_inputs.raw_evidence` 重建。
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.budget_inputs import HISTORY, item_inputs, raw_evidence, window_at
from benchmarks.coding.edit_surface_oracle import oracle_row
from benchmarks.coding.frozen_ablation import (
    FACTORIAL,
    POLICIES,
    build_plan,
    frozen_reads,
    load,
    parents,
)
from benchmarks.coding.generation_determinism import flush
from benchmarks.coding.prompt_evidence_usage import analyse
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET, codec, digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError

FIRST_LIMIT = 1024
ARMS = ("statement", "sr")


def _pair_rows(path: Path) -> dict[tuple[str, str, str], dict[str, Any]]:
    """读配对基线结果行，按 (project, task, noise) 索引。"""
    data = json.loads(path.read_text("utf8"))
    rows = data.get("rows", [])
    if not rows:
        raise DMSAError("paired baseline has no rows")
    return {(r["project"], r["task"], r["noise"]): r for r in rows}


def _execute(
    item: dict[str, Any],
    labs: list[Path],
    tokenizer: Any,
    model: str,
    exp: Path,
    arm: str,
    flush_mode: str,
) -> dict[str, Any]:
    """跑一个臂的一次生成：与预算消融同输入，只换编辑表示。"""
    repo, case, _ = item_inputs(item, labs)
    raw = raw_evidence(item, labs, tokenizer, exp)["raw"]
    evidence = window_at(tokenizer, raw, BUDGET)
    cache = exp / "cache"
    base = {
        "project": item["project"],
        "task": item["task"],
        "noise": item["noise"],
        "split": item["split"],
        "arm": arm,
        "evidence_budget": BUDGET,
        "first_limit": FIRST_LIMIT,
        "evidence_mode": "keep",
        "flush": flush_mode,
        "model": model,
        "evidence_digest": digest(evidence),
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, case["revision"], root)
        reads = frozen_reads(root, item["previous_points"])
        if flush_mode:
            tag = f"edit-surface-{item['project']}-{item['task'][:7]}-{item['noise']}-{arm}"
            flush(tag, flush_mode)
        try:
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
                first_limit=FIRST_LIMIT,
                evidence_mode="keep",
                statement_edits=arm == "statement",
                search_replace=arm == "sr",
            )
        except DMSAError as exc:
            return {
                **base,
                "status": "incomplete_generation",
                "error": str(exc),
                "first_complete": False,
                "final_complete": False,
                "edit_status": "incomplete_generation",
                "judged": False,
                "test_exit": None,
                "unscorable": False,
                "old_exit": None,
                "pass": False,
                "attempts": [],
                "test_log": "",
            }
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
            report = analyse(key, entry, tokenizer, BUDGET)
            attempts.append(
                {
                    "prompt_hash": key,
                    "eval_count": report["eval_count"],
                    "done_reason": report["done_reason"],
                    "schema_fallback": report["schema_fallback"],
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
        "pass": bool(judged and code == 0 and old_exit in (0, None)),
        "attempts": attempts,
        "test_log": detail[-600:],
    }


def run(
    mode: str,
    labs: list[Path],
    exp: Path,
    output: Path,
    arms: list[str],
    pair: Path | None,
) -> None:
    """两种模式都先验证冻结计划指纹未变。"""
    history = load(HISTORY)
    plan = build_plan(labs, history["model"])
    if digest([history["model"], plan, POLICIES, sorted(FACTORIAL)]) != history["plan_sha256"]:
        raise DMSAError("recomputed plan differs from the historical frozen plan")
    selected = [i for i in plan if i["factorial"]]
    if mode == "oracle":
        write(output, {"mode": "oracle", "rows": [oracle_row(item, labs) for item in selected]})
        return
    unknown = [a for a in arms if a not in ARMS]
    if unknown:
        raise DMSAError(f"unknown edit-surface arms: {unknown}")
    if pair is None:
        raise DMSAError("run mode requires --pair baseline result file")
    baseline = _pair_rows(pair)
    tokenizer = codec()
    model = version()
    if any(r["model"] != model for r in baseline.values()):
        raise DMSAError("paired baseline was generated by another model")
    result: dict[str, Any] = {"mode": "run", "pair": str(pair), "model": model, "rows": []}
    if output.exists():
        result = json.loads(output.read_text("utf8"))
    done = {(r["task"], r["noise"], r["arm"]) for r in result["rows"]}
    for item in selected:
        for arm in arms:
            if (item["task"], item["noise"], arm) in done:
                continue
            row = _execute(item, labs, tokenizer, model, exp, arm, "deep")
            prior = baseline.get((item["project"], item["task"], item["noise"]))
            if prior is None:
                raise DMSAError("paired baseline is missing this factorial row")
            row["baseline_pass"] = prior["pass"]
            row["baseline_edit_status"] = prior["edit_status"]
            row["delta"] = int(row["pass"]) - int(prior["pass"])
            result["rows"].append(row)
            write(output, result)
    write(output, result)


def main() -> None:
    """命令行入口：oracle 先行，run 做配对实测。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("oracle", "run"))
    parser.add_argument("pilot", type=Path)
    parser.add_argument("confirmation", type=Path)
    parser.add_argument("experiment", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arms", default="sr,statement")
    parser.add_argument("--pair", type=Path)
    args = parser.parse_args()
    labs = [args.pilot.resolve(), args.confirmation.resolve()]
    exp = args.experiment.resolve()
    exp.mkdir(parents=True, exist_ok=True)
    seed = exp.parent / "budget-ablation-1212-32b" / "evidence"
    if seed.is_dir():
        target = exp / "evidence"
        target.mkdir(parents=True, exist_ok=True)
        for name in seed.glob("*.json"):
            if not (target / name.name).exists():
                shutil.copyfile(name, target / name.name)
    run(
        args.mode,
        labs,
        exp,
        args.output.resolve(),
        [a for a in args.arms.split(",") if a],
        args.pair.resolve() if args.pair else None,
    )


if __name__ == "__main__":
    main()
