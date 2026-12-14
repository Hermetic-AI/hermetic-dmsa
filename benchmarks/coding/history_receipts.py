"""双相位构造器扩展（goal 提示词 P0-C 的记忆侧材料）: 给截止点前的祖先提交配真实复测对.

冻结计划的「自然提交历史」只有标题与源码差异。实测这种回合写进 ``CodingMemory``
后**不产生任何经验卡**（user + assistant 两条消息 → episode 0 张、
``episode_versions`` 0 行、``evidence_fields`` 0 行）, 所以判别、条件分支、历史链
在真实语料上无从触发。:mod:`benchmarks.coding.contrast_two_phase` 升级的是历史
回执缓存, 本模块补上缺的那一环 —— 真实 pytest:

对每道题历史里的每个祖先提交 ``ref``, 取该提交里测试体或装饰器发生变化的检查节点
（与 ``public_cases.candidate`` 同一口径）, 在两个隔离检出里各跑一次真实 pytest:
``ref^``（原实现, 叠加 ``ref`` 的测试文件）与 ``ref``（应用该修法）, 记同一检查的
``before`` / ``after``。只有「修改前失败、修改后通过」的相反对才拼进记忆回合 ——
失败行放在补丁之前, 通过行放在补丁之后。判定行全部来自真实运行, 不合成、不用
模型生成; 没有相反对的回合如实标注并保持无回执形态。

每条 (题, 提交) 都过 ``cutoff_visibility``: 解决点必须是该题截止点的祖先,
``future_commit`` 一律剔除并计数; 环境异常（收集失败、全部跳过、超时）按
``old_tests`` 口径单独记账, 不当成反例。全部数字是本地代理指标。
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from benchmarks.coding.cutoff_visibility import FUTURE_COMMIT, VISIBLE, audit_check
from benchmarks.coding.pilot_plan import repo_path
from benchmarks.coding.public_cases import checkout, git, independent_tests, test_nodes
from benchmarks.coding.public_replay import digest
from benchmarks.coding.real_trajectories import classify_exit
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

MAX_NODES_PER_TURN = 3
FAIL_THEN_PASS = "fail_then_pass"
NO_OPPOSITE_PAIR = "no_opposite_pair"
NO_CHANGED_TESTS = "no_changed_tests"
RECEIPT_STATES = (FAIL_THEN_PASS, NO_OPPOSITE_PAIR, NO_CHANGED_TESTS)
_STATE = {"passed": "PASSED", "failed": "FAILED"}


def turn_nodes(repo: Path, ref: str) -> list[str]:
    """祖先提交里测试体或装饰器变化的检查节点; 无测试改动时返回空.

    与 ``public_cases.candidate`` 同一口径, 但只认 ``ref^..ref`` 都存在的测试文件
    里**发生变化的既有节点**; 新增的测试文件同样计入（``before`` 侧没有旧体）。
    """
    parent = git(repo, "rev-parse", ref + "^").decode().strip()
    files = git(repo, "diff", "--diff-filter=ACMRT", "--name-only", parent, ref)
    tests = [
        name
        for name in files.decode("utf8").splitlines()
        if "tests" in Path(name).parts[:-1] and Path(name).match("test_*.py")
    ]
    nodes: list[str] = []
    for path in tests:
        old = git(repo, "ls-tree", "-r", "--name-only", parent, "--", path).decode().splitlines()
        before: dict[str, str] = {}
        if old:
            before = test_nodes(git(repo, "show", f"{parent}:{path}"))
        after = test_nodes(git(repo, "show", f"{ref}:{path}"))
        nodes.extend(f"{path}::{name}" for name, tree in after.items() if before.get(name) != tree)
    return sorted(nodes)[:MAX_NODES_PER_TURN]


def receipt_text(pairs: list[dict[str, Any]], phase: str) -> str:
    """把一个相位的判定行拼成工具回执正文; 环境异常的行不写（不合成判定）。"""
    lines = [f"{pair['node']} {_STATE[pair[phase]]}" for pair in pairs if pair[phase] in _STATE]
    return "\n".join(lines) + ("\n" if lines else "")


def measure(repo: Path, ref: str, nodes: list[str]) -> list[dict[str, str]]:
    """在两个隔离检出里逐节点各跑一次真实 pytest, 返回 ``before`` / ``after`` 判定。"""
    pairs: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        before_root, after_root = Path(tmp) / "before", Path(tmp) / "after"
        checkout(repo, ref + "^", before_root)
        checkout(repo, ref, after_root)
        for node in nodes:
            before = classify_exit(independent_tests(repo, ref, before_root, [node])[0])
            after = classify_exit(independent_tests(repo, ref, after_root, [node])[0])
            pairs.append({"node": node, "before": before, "after": after})
    return pairs


def upgrade_turn(turn: dict[str, Any], pairs: list[dict[str, str]]) -> dict[str, Any]:
    """把相反对拼进历史回合: 失败行置于补丁前, 通过行置于补丁后.

    没有相反对时回合原样返回并标注原因 —— 不为了让卡成立而编造回执。
    """
    opposite = [pair for pair in pairs if pair["before"] == "failed" and pair["after"] == "passed"]
    messages = list(turn.get("messages") or [])
    # 没有补丁消息的回合放不下「失败行 → 补丁 → 通过行」: 不硬拼, 按无相反对处理。
    status = FAIL_THEN_PASS if opposite and len(messages) >= 2 else NO_OPPOSITE_PAIR
    upgraded: dict[str, Any] = {**turn, "receipt_status": status, "pairs": pairs}
    if status == FAIL_THEN_PASS:
        upgraded["messages"] = [
            messages[0],
            {"role": "tool", "content": receipt_text(opposite, "before")},
            messages[1],
            {"role": "tool", "content": receipt_text(opposite, "after")},
        ]
    return upgraded


def turn_status(pairs: list[dict[str, str]]) -> str:
    """一组复测对的回合形态: 有相反对才是 ``fail_then_pass``。"""
    opposite = [pair for pair in pairs if pair["before"] == "failed" and pair["after"] == "passed"]
    return FAIL_THEN_PASS if opposite else NO_OPPOSITE_PAIR


def measure_turn(repo: Path, ref: str) -> dict[str, Any]:
    """量一个祖先提交: 没有测试改动直接记 ``no_changed_tests``, 否则跑复测对。"""
    nodes = turn_nodes(repo, ref)
    if not nodes:
        return {"ref": ref, "nodes": [], "pairs": [], "receipt_status": NO_CHANGED_TESTS}
    pairs = measure(repo, ref, nodes)
    return {"ref": ref, "nodes": nodes, "pairs": pairs, "receipt_status": turn_status(pairs)}


def _visibility(case: dict[str, Any], ref: str, repo: Path) -> str:
    """解决点相对该题截止点的可见性（祖先口径）。"""
    return audit_check(str(case["revision"]), ref, repo=repo)


def build(
    plan_path: Path, labs: list[Path], *, minutes: float, cache_path: Path | None = None
) -> dict[str, Any]:
    """逐题逐回合量复测对并升级回合; 结果按 (repo, ref) 缓存, 硬时间预算到点即停。"""
    plan = json.loads(plan_path.read_text("utf8"))
    deadline = time.monotonic() + minutes * 60
    measured: dict[tuple[str, str], dict[str, Any]] = {}
    if cache_path is not None and cache_path.exists():
        cached = json.loads(cache_path.read_text("utf8"))
        for key, row in cached.get("turns", {}).items():
            repo_name, _, ref = key.partition("/")
            measured[(repo_name, ref)] = row
    items: list[dict[str, Any]] = []
    counts: dict[str, int] = dict.fromkeys(RECEIPT_STATES, 0)
    visibility = dict.fromkeys((VISIBLE, FUTURE_COMMIT, "missing", "unknown"), 0)
    stopped: str | None = None
    for item in plan["items"]:
        case = item["case"]
        repo = repo_path(labs, str(case["repo"]))
        history: list[dict[str, Any]] = []
        for turn in item["history"]:
            key = (str(case["repo"]), str(turn["request_id"]))
            if key not in measured:
                if time.monotonic() >= deadline:
                    stopped = "time_budget"
                    break
                try:
                    measured[key] = measure_turn(repo, key[1])
                except (OSError, DMSAError) as exc:
                    measured[key] = {
                        "ref": key[1],
                        "nodes": [],
                        "pairs": [],
                        "receipt_status": NO_OPPOSITE_PAIR,
                        "error": f"{type(exc).__name__}: {exc}"[:300],
                    }
            row = measured[key]
            visibility[_visibility(case, key[1], repo)] += 1
            history.append(upgrade_turn(turn, row["pairs"]))
        statuses = [turn["receipt_status"] for turn in history]
        for status in statuses:
            counts[status] += 1
        items.append(
            {
                **{key: value for key, value in item.items() if key != "history"},
                "history": history,
                "upgraded_history_hash": digest(history),
                "turns": len(history),
                "turns_with_receipt": statuses.count(FAIL_THEN_PASS),
            }
        )
        if stopped:
            break
    pairs = [pair for row in measured.values() for pair in row["pairs"]]
    turns = {
        f"{repo}/{ref}": {**row, "error": row.get("error")}
        for (repo, ref), row in sorted(measured.items())
    }
    return {
        "official_score": None,
        "purpose": "记忆侧材料: 截止点前祖先提交的真实复测对（双相位构造器扩展）",
        "plan": plan_path.name,
        "stopped_reason": stopped,
        "counts": {
            "n_tasks": len(items),
            "n_turns_measured": len(measured),
            "n_receipt_turns": counts[FAIL_THEN_PASS],
            "n_no_opposite_pair": counts[NO_OPPOSITE_PAIR],
            "n_no_changed_tests": counts[NO_CHANGED_TESTS],
            "n_checks_run": len(pairs),
            "n_opposite_pairs": sum(
                pair["before"] == "failed" and pair["after"] == "passed" for pair in pairs
            ),
            "n_environment": sum(
                "environment_error" in (pair["before"], pair["after"]) for pair in pairs
            ),
            "visibility": visibility,
        },
        "turns": turns,
        "items": items,
        "caveats": (
            "只有「修改前失败、修改后通过」的相反对进记忆; 环境异常不当成反例; "
            "判定行全部来自真实 pytest; 本地代理指标。"
        ),
    }


def main() -> None:
    """按命令行量复测对并落盘升级后的回合清单。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--lab", type=Path, action="append", required=True)
    parser.add_argument("--minutes", type=float, default=120.0)
    parser.add_argument("--cache", type=Path, default=None, help="给定则复用上次已量的回合")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = build(
        args.plan.resolve(),
        [lab.resolve() for lab in args.lab],
        minutes=args.minutes,
        cache_path=args.cache.resolve() if args.cache else None,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info("history receipts written", output=str(args.output), counts=payload["counts"])


if __name__ == "__main__":
    main()
