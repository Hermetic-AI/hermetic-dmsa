"""在干净父版本上应用模型补丁，再跑目标测试与预先冻结的既有测试。

从 :mod:`benchmarks.coding.test_history_trials` 拆出来，供所有按题补读/历史测试补读的实验臂共用。
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from benchmarks.coding.patch_audit import audit_patch
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_solver import package_files, solve
from benchmarks.coding.source_read_trials import read_window
from dmsa.errors import DMSAError


def solve_and_judge(
    repo,
    item,
    evidence,
    model,
    cache,
    reads,
    tok,
    *,
    first_limit=256,
    scoped=False,
    audit=False,
    behavior=None,
    statement_edits=False,
    target_summary=False,
    cited_parent_node=None,
    protect_old_tests=False,
):
    """在干净父版本应用模型补丁，然后运行目标测试和预先冻结的既有测试。"""
    case = item["case"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, case["revision"], root)
        if protect_old_tests:
            from benchmarks.coding.behavior_check import BehaviorCheck
            from benchmarks.coding.old_test_guard import OldTestGuard

            if behavior is not None:
                raise DMSAError("choose one historical behavior checker")
            behavior = BehaviorCheck(OldTestGuard(repo, case["revision"], root, item["guards"]))
        before = package_files(root, repo.name) if audit else {}
        answer = solve(
            root,
            case["query"],
            repo.name,
            evidence,
            model,
            cache,
            extra=reads[0],
            second=reads[1],
            read_window=lambda s: read_window(tok, s),
            repair=True,
            first_limit=first_limit,
            scoped=scoped,
            behavior=behavior,
            **({"statement_edits": True} if statement_edits else {}),
        )
        if cited_parent_node and answer["edit_status"] == "edited":
            measured: dict[str, str] = {}
            rc, _ = independent_tests(
                repo, case["revision"], root, [cited_parent_node], case_outcomes=measured
            )
            if rc not in (0, 1) or not measured:
                raise DMSAError("cited parent test unavailable")
            answer["cited_parent_cases"] = measured
        guard, guard_log = (
            independent_tests(repo, case["revision"], root, item["guards"], trace=True)
            if item["guards"]
            else (None, "")
        )
        raw_guard = guard
        outcomes: dict[str, str] = {}
        code, detail = judge(
            repo,
            case,
            root,
            answer["edit_status"],
            **({"case_outcomes": outcomes} if target_summary else {}),
        )
        if target_summary:
            answer["target_cases"] = outcomes
            totals = re.findall(
                r"^((?:\d+ (?:failed|passed|skipped|errors?|warnings?)(?:, )?)+) in [\d.]+s",
                detail,
                re.M,
            )
            answer["target_summary"] = totals[-1] if totals else None
        if (
            guard == 2
            and code == 1
            and detail.startswith("candidate_edit_broke_collection")
            and set(re.findall(r"^E\s+(.+Error: .+)$", guard_log, re.M))
            & set(re.findall(r"^E\s+(.+Error: .+)$", detail, re.M))
        ):
            guard = 1
        if code not in (0, 1) or guard not in (0, 1, None):
            raise DMSAError(f"judge incomplete {repo.name}: {detail}")
        if audit:
            answer.update(
                audit_patch(repo, case["revision"], root, before, code == 0 and guard in (0, None))
            )
    return {
        "test_exit": code,
        "guard_raw": raw_guard,
        "guard_exit": guard,
        "passed": code == 0 and guard in (0, None),
        **answer,
    }
