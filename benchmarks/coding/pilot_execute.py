"""机制预试验的执行（goal 提示词 P1-A）: 逐臂求解、判分、旧测试保护、按预算硬停.

与 :mod:`benchmarks.coding.budget_ablation.execute` 同一套求解与判分口径（同一解题器、
同一首轮档位 256、同一判分器、同一旧测试保护）, 区别只在证据供给来自
:mod:`benchmarks.coding.pilot_supply`, 以及核验臂多一次**有出处的补读**: 把被核验的
记忆所指的补丁位置（旧版本的路径与符号线索）回到当前截止点检出里解析成一段可编辑
源码, 额度与既有补读相同（``BUDGET`` 个 token）。解析不到就不补读, 如实记
``resolved=False`` —— 不猜位置。

模型预算: 每行记录这一行有没有真的调用模型（提示已在缓存里的行不算）; 首轮生成
累计达到 ``max_first_round`` 立即停止。纠错重试另计, 不占这个上限。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.frozen_ablation import parents
from benchmarks.coding.old_tests import NOT_RUN, guard_after_target_pass
from benchmarks.coding.pilot_arms import check_policy
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET
from benchmarks.coding.public_solver import package_files, solve
from benchmarks.coding.source_read_trials import read_window
from dmsa.errors import DMSAError
from dmsa.memory import SourceReader
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def reread(root: Path, package: str, query: str, target: Any, tokenizer: Any) -> Any:
    """把旧经验所指的 (路径, 符号) 回到当前检出里解析成一段补读; 解析不到返回 None。"""
    if not target:
        return None
    path, symbol = target
    files = package_files(root, package)
    if path not in files:
        return None

    def tokens(text: str) -> int:
        return len(tokenizer.encode(text).ids)

    return SourceReader({path: files[path]}).read(
        query,
        f"[path={path}][symbol={symbol}]",
        {},
        target=(path, symbol),
        token_count=tokens,
        max_tokens=BUDGET,
    )


def _incomplete(base: dict[str, Any], exc: DMSAError) -> dict[str, Any]:
    """Ollama 返回残缺载荷时如实记一行, 不让整轮崩掉（与预算消融同口径）。"""
    error = str(exc)[:300]
    return {
        **base,
        "status": "incomplete_generation",
        "error": error,
        "first_complete": False,
        "final_complete": False,
        "initial_status": "incomplete_generation",
        "initial_error": error,
        "edit_status": "incomplete_generation",
        "final_error": error,
        "input_tokens": 0,
        "output_tokens": 0,
        "judged": False,
        "test_exit": None,
        "unscorable": False,
        "old_exit": None,
        "guard_status": NOT_RUN,
        "pass": False,
        "prompt_hashes": [],
        "fresh_generations": 0,
        "cache_hit": False,
        "test_log": "",
    }


def execute(
    item: dict[str, Any],
    repo: Path,
    arm: str,
    evidence: str,
    target: Any,
    *,
    model: str,
    tokenizer: Any,
    cache: Path,
) -> dict[str, Any]:
    """跑一个臂在一道题上的一次求解: 重建检出、按需补读、生成、应用编辑、判分与保护。"""
    case = item["case"]
    repo_name = str(case["repo"])
    base: dict[str, Any] = {
        "repo": repo_name,
        "task": str(case["task"]),
        "kind": str(case.get("kind")),
        "revision": str(case["revision"]),
        "arm": arm,
        "model": model,
    }
    before = {path.name for path in cache.glob("*.json")} if cache.exists() else set()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, str(case["revision"]), root)
        policy = check_policy(arm)
        extra = None
        if policy is not None and policy != "never":
            extra = reread(root, repo_name, str(case["query"]), target, tokenizer)
        base["reread"] = {
            "target": list(target) if target else None,
            "resolved": extra is not None,
            "path": extra.path if extra else None,
            "symbol": extra.symbol if extra else None,
            "lines": len(extra.lines) if extra else 0,
        }
        try:
            result = solve(
                root,
                str(case["query"]),
                repo_name,
                evidence,
                model,
                cache,
                extra=extra,
                read_window=(lambda text: read_window(tokenizer, text)) if extra else None,
                repair=True,
                first_limit=256,
            )
        except DMSAError as exc:
            return _incomplete(base, exc)
        judged = result["edit_status"] == "edited"
        code, detail = judge(repo, case, root, result["edit_status"]) if judged else (None, "")
        old_exit, guard, audit = None, NOT_RUN, {}
        if judged and code == 0:
            with tempfile.TemporaryDirectory() as old_tmp:
                old_root = Path(old_tmp)
                checkout(repo, str(case["revision"]), old_root)
                nodes = parents(repo, case, old_root, audit)
                if nodes:
                    old_exit = independent_tests(repo, str(case["revision"]), root, nodes)[0]
                guard = guard_after_target_pass(audit, old_exit)
    fresh = [key for key in result["prompt_hashes"] if key + ".json" not in before]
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
        "prompt_hashes": result["prompt_hashes"],
        "fresh_generations": len(fresh),
        "cache_hit": not fresh,
        "test_log": detail[-600:],
    }


def receipt_path(exp: Path, task: dict[str, Any], arm: str) -> Path:
    """一行回执的落盘路径（题目录 / 臂）。"""
    return exp / "receipts" / f"{task['repo']}-{task['task'][:7]}" / f"{arm}.json"


def first_round_spent(rows: list[dict[str, Any]]) -> int:
    """真的调用过模型的首轮求解次数（缓存命中的行不算）。"""
    return sum(1 for row in rows if row.get("fresh_generations", 0) > 0)


def run_rows(
    items: list[dict[str, Any]],
    supplies: list[dict[str, Any]],
    repos: dict[str, Path],
    texts: dict[tuple[int, str], str],
    arms: list[str],
    *,
    model: str,
    tokenizer: Any,
    exp: Path,
    max_first_round: int,
) -> tuple[list[dict[str, Any]], bool]:
    """按 (题, 臂) 逐行执行; 已有回执直接读回, 首轮生成累计到上限即停。"""
    cache = exp / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = [
        json.loads(receipt_path(exp, task, arm).read_text("utf8"))
        for task in supplies
        for arm in arms
        if receipt_path(exp, task, arm).exists()
    ]
    exhausted = False
    for task in supplies:
        for arm in arms:
            path = receipt_path(exp, task, arm)
            if path.exists():
                continue
            if first_round_spent(rows) >= max_first_round:
                exhausted = True
                break
            row = execute(
                items[int(task["index"])],
                repos[task["repo"]],
                arm,
                texts[(int(task["index"]), arm)],
                task["supplies"][arm]["reread"]["target"],
                model=model,
                tokenizer=tokenizer,
                cache=cache,
            )
            row["evidence_digest"] = task["supplies"][arm]["digest"]
            row["supply"] = task["supplies"][arm]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(row, ensure_ascii=False), encoding="utf8")
            rows.append(row)
            LOG.info(
                "pilot row",
                repo=row["repo"],
                task=row["task"][:7],
                arm=arm,
                edit_status=row["edit_status"],
                passed=row["pass"],
                spent=first_round_spent(rows),
            )
        if exhausted:
            break
    return rows, exhausted
