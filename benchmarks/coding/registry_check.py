"""评测自检的登记表用途检查（由 :mod:`benchmarks.coding.precheck_checks` 汇总）.

单独成模块: ``precheck_checks`` 加入开发口径后超过单文件 300 行上限（AGENTS.md
硬规范）。``check_registry`` 在 ``precheck_checks`` 里原名再导出, 既有的
``from benchmarks.coding.precheck_checks import check_registry`` 不受影响。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from benchmarks.coding.precheck_base import MISSING_INPUT, _check
from benchmarks.coding.task_registry import PURPOSE_DEVELOPMENT, TaskRegistry

BLIND = "blind"
DEVELOPMENT = "development"
PURPOSES = (BLIND, DEVELOPMENT)


def check_registry(
    plan: dict[str, Any] | None, registry_path: Path | None, *, purpose: str = BLIND
) -> dict[str, Any]:
    """登记表用途检查（方案 §2.3）; 两种口径, 方向相反、缺一不可.

    - ``blind``（首次盲验 / 确认实验）: 计划题不得已被查看、已降级;
    - ``development``（预试验 / 调参实验）: 计划题必须是登记在册的开发题。未查看的
      保留题候选一律拦下 —— 拿它调参就把它烧掉了, 这比「看过开发题」严重得多;
      已永久降级的题视为开发题放行; 未登记的题同样拦下（登记表是权威清单）。

    登记表缺失记 not_applicable; 口径名未知直接拒绝。
    """
    if purpose not in PURPOSES:
        raise ValueError(f"unknown registry check purpose: {purpose}")
    if plan is None or registry_path is None or not registry_path.exists():
        return _check(
            "registry_blind",
            MISSING_INPUT,
            stop=True,
            detail="未提供 --plan 或 --registry; 登记表在 benchmarks/results/task-registry.json",
            evidence="-",
        )
    registry = TaskRegistry(registry_path)
    violations: list[str] = []
    unknown_tasks = 0
    items = plan.get("items") or []
    for item in items:
        case = item.get("case") or {}
        repo = str(case.get("repo"))
        # 登记表的任务键是目标提交（case.task）, 不是截止点父版本（case.revision）
        task_id = str(case.get("task") or case.get("revision"))
        if not repo or not task_id:
            continue
        record = registry.get(repo, task_id)
        if record is None:
            unknown_tasks += 1
            if purpose == DEVELOPMENT:
                violations.append(f"{repo}/{task_id[:7]} 未登记")
            continue
        if purpose == DEVELOPMENT:
            if record.purpose == PURPOSE_DEVELOPMENT or record.demoted_reason is not None:
                continue  # 开发题与已永久降级的题可以用于预试验, 看没看过都一样
            violations.append(f"{repo}/{task_id[:7]} 是保留题（{record.purpose}）, 不得用于调参")
        elif record.demoted_reason is not None:
            violations.append(f"{repo}/{task_id[:7]} demoted: {record.demoted_reason}")
        elif record.viewed():
            # 盲验口径下开发题也不例外: 看过结果就不再是首次盲验。
            violations.append(f"{repo}/{task_id[:7]} viewed at {record.first_result_at}")
    if violations:
        unique = list(dict.fromkeys(violations))  # 同题两种噪声只报一次
        headline = "不得用于开发实验" if purpose == DEVELOPMENT else "不能再进首次盲验"
        return _check(
            "registry_blind",
            "fail",
            stop=True,
            detail=f"[{purpose}] {len(unique)} 道计划题{headline}: {'; '.join(unique[:6])}",
            evidence=str(registry_path),
        )
    return _check(
        "registry_blind",
        "pass",
        stop=True,
        detail=(
            f"[{purpose}] 计划题用途合规; {unknown_tasks} 道未在登记表"
            + ("（无法判定, 须先登记）" if unknown_tasks else "")
        ),
        evidence=str(registry_path),
    )
