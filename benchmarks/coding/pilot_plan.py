"""12 题机制预试验的题目选型（goal 提示词 P1-A）: 选择规则先于任何求解器输出冻结.

为什么单独成模块: 研究议程把「基线全错时换题、扩样」列为头号造假路径, 题目一旦
看过求解器结果再调, 预试验就不再是预试验。本模块只用登记表与冻结计划里已有的事实
选题, 规则与随机种子写进计划文件; 计划落盘后内容不同即拒绝覆盖。

规则:
- 只取登记表里 ``purpose=development`` 的题。保留题候选（holdout-candidate /
  holdout-frozen）一律不碰, 哪怕还没查看过 —— 预试验会调参, 用了就烧掉;
- 题面与历史回合取自既有冻结计划（每题只取 ``noise=relevant`` 变体一次）;
- 每仓配额 ``PER_REPO``（仓间均衡: 满足「至少 3 仓」, 并让两级成组统计里各仓等权）;
- 仓内按 ``sha256(seed:repo:task)`` 升序取, 每步优先补当前取得少的那一类（bug /
  feature）, 两类都没有时才取剩下的;
- 登记在册但冻结计划里没有题面的开发题如实列入排除清单; 开发题不足 12 道直接
  报错停止, **不拿保留题替补、不换题**。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.coding.cutoff_visibility import VISIBLE, audit_check
from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.public_replay import digest
from benchmarks.coding.task_registry import PURPOSE_DEVELOPMENT, TaskRecord, TaskRegistry
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

SEED = 20261213
PILOT_SIZE = 12
# 4 + 3 + 3 + 2 = 12 题 / 4 仓; markupsafe 的开发题只有 2 道, 如实少取。
PER_REPO: dict[str, int] = {"boltons": 4, "jmespath": 3, "blinker": 3, "markupsafe": 2}
PLAN_NAMES = (
    "independent-plan.json",
    "independent-plan-ext-1208-b3.json",
    "independent-plan-ext-1208-b4.json",
    "independent-plan-ext-1208-b5.json",
)
RULE = (
    "登记表 purpose=development 的题; 题面与历史取自冻结计划的 relevant 变体; "
    "每仓配额 PER_REPO; 仓内按 sha256(seed:repo:task) 升序并优先补取得少的一类; "
    "开发题不足 12 道直接停止, 不拿保留题替补"
)
EXCLUDED = ("not_development", "no_frozen_case")


def _kind(row: dict[str, Any]) -> str:
    """一题的类别（bug / feature）; 缺失时记 unknown, 不猜。"""
    return str(row["case"].get("kind") or "unknown")


def _order(seed: int, repo: str, task: str) -> str:
    """仓内确定性排序键。"""
    return hashlib.sha256(f"{seed}:{repo}:{task}".encode()).hexdigest()


def _development_ids(path: Path) -> set[tuple[str, str]]:
    """从登记表文件读出全部开发题的 (repo, task_id)。"""
    payload = json.loads(path.read_text("utf8"))
    return {
        (str(task["repo"]), str(task["task_id"]))
        for task in payload.get("tasks", [])
        if task.get("purpose") == PURPOSE_DEVELOPMENT
    }


def candidates(
    registry: TaskRegistry, plans: list[dict[str, Any]], registry_path: Path
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """登记在册的开发题 × 冻结计划里的题面; 返回 (候选, 按原因分组的排除清单).

    未登记的题不属于本选型范围（登记表是权威清单, 直接忽略）; 登记为保留题的
    计划题逐条列入 ``not_development``, 证明没有拿保留题凑数。
    """
    excluded: dict[str, list[str]] = {reason: [] for reason in EXCLUDED}
    frozen: dict[tuple[str, str], dict[str, Any]] = {}
    for plan in plans:
        for item in plan.get("items") or []:
            case = item.get("case") or {}
            if item.get("noise") == "relevant":
                frozen[(str(case.get("repo")), str(case.get("task")))] = item
    pool: list[dict[str, Any]] = []
    for (repo, task), item in sorted(frozen.items()):
        record = registry.get(repo, task)
        if record is None:
            continue
        if record.purpose != PURPOSE_DEVELOPMENT:
            excluded["not_development"].append(f"{repo}/{task[:7]} {record.purpose}")
            continue
        pool.append({"case": item["case"], "history": item["history"], "record": record})
    frozen_keys = {(str(row["case"]["repo"]), str(row["case"]["task"])) for row in pool}
    for repo, task in sorted(_development_ids(registry_path) - frozen_keys):
        excluded["no_frozen_case"].append(f"{repo}/{task[:7]}")
    return pool, excluded


def select(
    pool: list[dict[str, Any]], *, seed: int = SEED, per_repo: dict[str, int] | None = None
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """按仓配额与确定性排序选题; 返回 (选中清单, 各仓缺口说明)."""
    quota = PER_REPO if per_repo is None else per_repo
    picked: list[dict[str, Any]] = []
    short: dict[str, list[str]] = {}
    for repo, want in sorted(quota.items()):
        remaining = sorted(
            (row for row in pool if str(row["case"]["repo"]) == repo),
            key=lambda row: _order(seed, repo, str(row["case"]["task"])),
        )
        chosen: list[dict[str, Any]] = []
        while remaining and len(chosen) < want:
            counts = Counter(_kind(row) for row in chosen)
            kinds = sorted({_kind(row) for row in remaining}, key=lambda k: (counts[k], k))
            nxt = next((row for row in remaining if _kind(row) == kinds[0]), remaining[0])
            chosen.append(nxt)
            remaining.remove(nxt)
        if len(chosen) < want:
            short[repo] = [f"{repo}: 需要 {want} 道, 只有 {len(chosen)} 道开发题可用"]
        picked.extend(chosen)
    return picked, short


def repo_path(labs: list[Path], repo: str) -> Path:
    """在多个实验目录里找仓库检出; 都没有时报错, 不猜路径。"""
    for lab in labs:
        path = lab / "sources" / repo
        if (path / ".git").exists():
            return path
    raise PilotError(f"checkout missing on disk: {repo}")


def _item(row: dict[str, Any], labs: list[Path]) -> dict[str, Any]:
    """把一条选中题展开成计划行, 并逐回合核对截止点可见性。"""
    case, turns, record = row["case"], row["history"], row["record"]
    assert isinstance(record, TaskRecord)  # narrowing for mypy
    repo = repo_path(labs, str(case["repo"]))
    visible = sum(
        audit_check(str(case["revision"]), str(turn["request_id"]), repo=repo) == VISIBLE
        for turn in turns
    )
    return {
        "case": case,
        "history": turns,
        "history_hash": digest(turns),
        "registered_purpose": record.purpose,
        "viewed_first_at": record.first_result_at,
        "history_visibility": {"checked": len(turns), VISIBLE: visible},
    }


def freeze(out: Path, labs: list[Path], registry_path: Path, *, seed: int = SEED) -> dict[str, Any]:
    """选题并落盘预试验计划; 已存在且内容不同时拒绝覆盖。

    冻结计划从第一个实验目录读; 仓库检出按给出顺序在各个目录里找。
    """
    registry = TaskRegistry(registry_path)
    plans = [
        json.loads(path.read_text("utf8"))
        for name in PLAN_NAMES
        if (path := labs[0] / name).exists()
    ]
    pool, excluded = candidates(registry, plans, registry_path)
    picked, short = select(pool, seed=seed)
    if len(picked) < PILOT_SIZE:
        raise PilotError(f"开发题不足 {PILOT_SIZE} 道: {len(picked)}; {short}")
    items = [_item(row, labs) for row in picked]
    manifest = {
        "purpose": "12 题机制预试验（选题一与选题三; goal 提示词 P1-A）",
        "official_score": None,
        "seed": seed,
        "per_repo": dict(PER_REPO),
        "selection_rule": RULE,
        "n_items": len(items),
        "repos": sorted({str(item["case"]["repo"]) for item in items}),
        "kinds": dict(Counter(_kind(item) for item in items)),
        "shortfalls": short,
        "excluded": excluded,
        "checkouts": {
            str(item["case"]["repo"]): str(repo_path(labs, str(item["case"]["repo"])))
            for item in items
        },
        "memory_token_budget": 256,
        "output_token_budget": 256,
        "triplets": (
            "not_constructed: 「可复用 / 明确不可复用 / 条件未知」三联题需要逐题的"
            "已核实适用性标签, 本计划只按仓与 bug/feature 均衡选题, 不伪造三联"
        ),
        "items": items,
    }
    if out.exists():
        if json.loads(out.read_text("utf8")) != manifest:
            raise PilotError("existing pilot plan differs; refuse to overwrite")
        return manifest
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return manifest


def main() -> None:
    """按命令行选题并冻结预试验计划。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, action="append", required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest = freeze(
        args.out.resolve(), [lab.resolve() for lab in args.lab], args.registry.resolve()
    )
    LOG.info(
        "pilot plan frozen",
        output=str(args.out),
        items=manifest["n_items"],
        repos=manifest["repos"],
        shortfalls=manifest["shortfalls"],
    )


if __name__ == "__main__":
    main()
