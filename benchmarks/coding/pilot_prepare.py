"""机制预试验的花预算前准备（goal 提示词 P1-A 的前置 / P0-B 的输入）.

在任何模型调用之前把四件事做完并落盘, 供自检门核对:

1. 记忆库: 带真实回执的历史回合 → ``CodingMemory``（:mod:`benchmarks.coding.pilot_memory`）;
2. 逐题供给: 同一份检索命中在八个臂下各自的证据正文、token 数、摘要与台账快照;
3. 核验结果: 五种策略选中的检查在截止点检出上的真实 pytest 判定（按题缓存,
   花预算前一次量完, 运行阶段不再跑测试）;
4. 审计: 历史回合的截止点可见性、各臂相对基线的对照是否成立、开关可触发数。

准备阶段不调模型。运行阶段用同一段代码重算供给并核对摘要, 对不上就拒绝运行 ——
保证「自检通过的输入」就是「真正送进模型的输入」。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.cutoff_visibility import audit_plan
from benchmarks.coding.pilot_arms import NOMEM, RAW, RULES, VERIFY_ARMS, arm_group, check_policy
from benchmarks.coding.pilot_memory import publish as publish_memory
from benchmarks.coding.pilot_memory import scope, user_id
from benchmarks.coding.pilot_plan import repo_path
from benchmarks.coding.pilot_supply import (
    REPRODUCES,
    Checkable,
    build_supply,
    conditions_of,
    plan_checks,
    targets_of,
    units_of,
    verify,
)
from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_replay import BUDGET, digest
from dmsa.memory import CodingMemory

CHECK_BUDGET = 2
TOP_K = 5
ALL_ARMS = (NOMEM, RAW, RULES, *VERIFY_ARMS)
SEP = "\x00"


def load_items(receipts_path: Path) -> list[dict[str, Any]]:
    """读带真实回执的回合清单（history_receipts.build 的 items）。"""
    payload = json.loads(receipts_path.read_text("utf8"))
    items = payload.get("items") or []
    if not items:
        raise ValueError(f"{receipts_path.name} has no items")
    return items


def _key(unit: Checkable) -> str:
    """一道题内的核验缓存键: 来源 id + 检查节点。"""
    return f"{unit.unit_id}{SEP}{unit.check}"


def _reread_target(
    picked: list[Checkable], verified: dict[str, str], targets: dict[str, Any]
) -> dict[str, Any]:
    """补读目标: 优先「历史失败在当前复现」的那条记忆所指的位置, 否则取首选检查的来源。"""
    wanted = next((unit for unit in picked if verified[_key(unit)] == REPRODUCES), None)
    if wanted is None and picked:
        wanted = picked[0]
    if wanted is None:
        return {"unit": None, "target": None}
    return {"unit": wanted.unit_id, "target": targets.get(wanted.unit_id)}


def _supply_row(
    supply: Any,
    picked: list[Checkable],
    verified: dict[str, str],
    targets: dict[str, Any],
    arm: str,
) -> dict[str, Any]:
    """一条供给的可序列化摘要（不含正文, 正文用摘要核对）。"""
    stages = supply.ledger.get("per_stage", {})
    return {
        "group": arm_group(arm),
        "ledger": supply.ledger,
        "pre_window_digest": supply.meta.get("raw_digest"),
        "tokens": supply.meta.get("tokens"),
        "chars": len(supply.text),
        "digest": digest(supply.text),
        "n_hits": supply.n_hits,
        "n_delivered": stages.get("delivered", 0),
        "n_check_executed": stages.get("check_executed", 0),
        "checks": [(unit.check, verified[_key(unit)]) for unit in picked],
        "verification": supply.meta.get("verification"),
        "reread": _reread_target(picked, verified, targets),
    }


def task_supplies(
    memory: CodingMemory,
    index: int,
    item: dict[str, Any],
    repo: Path,
    tokenizer: Any,
    verified: dict[str, str],
    texts: dict[tuple[int, str], str] | None = None,
) -> dict[str, Any]:
    """一道题在全部臂下的供给; ``verified`` 是该题的核验缓存（缺的键就地补量）。

    ``texts`` 给定时收集各臂真正交给解题器的证据正文, 供运行阶段直接使用。
    """
    case = item["case"]
    repo_name = str(case["repo"])
    hits = memory.search(str(case["query"]), user_id(index), TOP_K, repo=repo_name)
    ids = [str(hit.id) for hit in hits]
    user_scope = scope(index, repo_name)
    conditions = conditions_of(memory, user_scope, ids)
    targets = targets_of(hits)
    units = units_of(hits, conditions)
    selected = {arm: plan_checks(units, arm, budget=CHECK_BUDGET) for arm in ALL_ARMS}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, str(case["revision"]), root)
        for arm in VERIFY_ARMS:
            for unit in selected[arm]:
                if _key(unit) not in verified:
                    measured = verify([unit], repo, case, root)
                    verified.update(
                        {
                            f"{owner}{SEP}{check}": state
                            for (owner, check), state in measured.items()
                        }
                    )
    supplies = {}
    for arm in ALL_ARMS:
        policy = check_policy(arm)
        outcomes = (
            None
            if policy is None or policy == "never"
            else {(unit.unit_id, unit.check): verified[_key(unit)] for unit in selected[arm]}
        )
        supply = build_supply(
            arm,
            hits,
            tokenizer=tokenizer,
            budget=BUDGET,
            conditions=conditions,
            outcomes=outcomes,
            cutoff=str(case["revision"]),
        )
        if texts is not None:
            texts[(index, arm)] = supply.text
        supplies[arm] = _supply_row(supply, selected[arm], verified, targets, arm)
    return {
        "index": index,
        "repo": repo_name,
        "task": str(case["task"]),
        "n_hits": len(hits),
        "n_cards": sum(1 for hit in hits if "role=episode" in str(hit.content)),
        "units": [
            {"id": unit.source_id, "outcome": unit.outcome, "check": unit.discriminating_check}
            for unit in units
        ],
        "supplies": supplies,
    }


def contrast(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """各臂相对基线的对照: 证据正文与基线不同的题数; 全部相同即未形成对照。"""
    by_arm: dict[str, Any] = {}
    for arm in ALL_ARMS:
        changed = sum(
            task["supplies"][arm]["digest"] != task["supplies"][NOMEM]["digest"] for task in tasks
        )
        by_arm[arm] = {"n_changed_vs_nomem": changed, "n_tasks": len(tasks)}
    effective = any(by_arm[arm]["n_changed_vs_nomem"] for arm in ALL_ARMS if arm != NOMEM)
    return {
        "n_cases": len(tasks),
        "by_arm": by_arm,
        "rules_vs_raw": sum(
            task["supplies"][RULES]["digest"] != task["supplies"][RAW]["digest"] for task in tasks
        ),
        "verdict": "effective_contrast" if effective else "no_effective_contrast",
        "stop_expensive_generation": not effective,
    }


def prepare(
    exp: Path,
    receipts_path: Path,
    labs: list[Path],
    *,
    tokenizer: Any,
    tag: str,
    texts: dict[tuple[int, str], str] | None = None,
) -> dict[str, Any]:
    """花预算前的全部准备并落盘; 记忆库与核验缓存已存在时复用, 不覆盖结果文件。"""
    items = load_items(receipts_path)
    db = exp / f"memory-{tag}.sqlite"
    report_path = exp / f"memory-{tag}.json"
    if db.exists():
        report = json.loads(report_path.read_text("utf8"))
        memory = CodingMemory(db)
    else:
        report, memory = publish_memory(items, db)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    cache_path = exp / f"verify-cache-{tag}.json"
    saved: dict[str, str] = json.loads(cache_path.read_text("utf8")) if cache_path.exists() else {}
    tasks = []
    try:
        for index, item in enumerate(items):
            repo = repo_path(labs, str(item["case"]["repo"]))
            prefix = f"{item['case']['repo']}{SEP}{item['case']['task']}{SEP}"
            local = {k[len(prefix) :]: v for k, v in saved.items() if k.startswith(prefix)}
            tasks.append(task_supplies(memory, index, item, repo, tokenizer, local, texts))
            saved.update({prefix + key: value for key, value in local.items()})
    finally:
        memory.close()
    cache_path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf8")
    visibility = audit_plan(
        {
            "check": str(turn["request_id"])[:12],
            "cutoff": str(item["case"]["revision"]),
            "resolution": str(turn["request_id"]),
            "repo": repo_path(labs, str(item["case"]["repo"])),
        }
        for item in items
        for turn in item["history"]
    )
    return {
        "official_score": None,
        "purpose": "机制预试验的花预算前准备（记忆库 / 逐题供给 / 核验结果 / 审计）",
        "memory": report,
        "visibility": visibility,
        "contrast": contrast(tasks),
        "n_tasks": len(tasks),
        "tasks": tasks,
    }
