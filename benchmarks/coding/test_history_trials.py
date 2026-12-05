"""在此前未评测的仓库，用相同历史文字对照按题补读与历史测试补读。"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from benchmarks.coding.chain_http import _http
from benchmarks.coding.chain_read import targeted
from benchmarks.coding.chain_trials import _budget
from benchmarks.coding.frozen_ablation import parents
from benchmarks.coding.patch_audit import audit_patch
from benchmarks.coding.public_cases import candidate, checkout, git, independent_tests, verify
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_localization import gold_spans
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import excerpts, package_files, solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError

TASKS = {"blinker": ["00e3d22", "e27fc05"], "cachetools": ["5af4208", "01eba78"]}


def old_suite(repo, revision, *, observe_operations=False):
    """整个旧测试集在祖先版本运行，先于查询选择。只保留实测通过的节点。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "src-tree"
        checkout(repo, revision, root)
        ini = Path(tmp) / "pytest.ini"
        ini.write_text("[pytest]\n", encoding="utf8")
        env = {
            **os.environ,
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONUTF8": "1",
            "PYTHONPATH": os.pathsep.join(
                map(str, (root / "src", root, Path(__file__).resolve().parent))
            ),
            "DMSA_HISTORICAL_RESULTS": str(Path(tmp) / "observed.json"),
        }
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "source_location_plugin",
                *(["-p", "operation_probe_plugin"] if observe_operations else []),
                "-c",
                str(ini),
                "--color=no",
                "--tb=no",
                "-v",
                "-o",
                "console_output_style=classic",
                "tests",
            ],
            cwd=root,
            env={**env, "DMSA_PROBE_OPERATIONS": str(Path(tmp) / "operations.json")},
            capture_output=True,
            timeout=120,
        )
        logs = result.stdout.decode("utf8", "replace").replace("\\", "/")
        if result.returncode not in (0, 1):
            raise DMSAError("historical test collection failed: " + logs[-500:])
        nodes = json.loads((Path(tmp) / "observed.json").read_bytes())
        operations = (
            json.loads((Path(tmp) / "operations.json").read_bytes()) if observe_operations else {}
        )
        if not nodes:
            raise DMSAError("no historical passing nodes: " + logs[-400:])
        turns = []
        for index, (node, origin) in enumerate(sorted(nodes.items())):
            body = f"[historical-pytest rev={revision}]\n{node} PASSED"
            file, _, name = node.partition("::")
            inferred = file + "::" + name.partition("[")[0].replace("::", ".")
            if origin and origin != inferred and origin.startswith(("test/", "tests/")):
                body += "\ndefinition=" + origin
            if node in operations:
                body += "\nobserved_operations=" + ",".join(operations[node])
            turns.append(
                {
                    "request_id": f"{revision}-{index}",
                    "session_id": revision,
                    "messages": [{"role": "tool", "content": body}],
                }
            )
        return turns


def plan(lab):
    """冻结所有题目的父版本、历史测试来源以及同一判分目标。"""
    items = []
    for name, refs in TASKS.items():
        repo = lab / "sources" / name
        for ref in refs:
            case = candidate(repo, ref, "bug")
            preflight = verify(repo, case)
            if preflight["status"] != "ready":
                raise DMSAError(f"unusable upstream test {name}/{ref}: {preflight}")
            rev = git(repo, "rev-parse", case["revision"] + "~5").decode().strip()
            turns = old_suite(repo, rev)
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(repo, case["revision"], root)
                guards = parents(repo, case, root)
            items.append({"case": case, "old_revision": rev, "history": turns, "guards": guards})
    return items


def visibility(lab, rows):
    """所有判分结束后，核对每题可编辑源码与上游实际改动的交集。"""
    result = []
    for row in rows:
        if row["repeat"] or row["arm"] != "historical_test":
            continue
        repo = lab / "sources" / row["repo"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(repo, row["revision"], root)
            visible = {
                path: set(map(int, re.findall(r"^(\d+)\|", text, re.M)))
                for path, text in excerpts(root, row["query"], repo.name).items()
            }
        spans = gold_spans(repo, row)
        result.append(
            {
                "repo": repo.name,
                "task": row["task"],
                "gold_hunks": len(spans),
                "initial_visible": sum(
                    bool(visible.get(path, set()).intersection(span)) for path, span in spans
                ),
            }
        )
    return result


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


def run(lab, output):
    """相同模型、问题、历史、预算，唯一变化是补读位置。两轮使用独立回答缓存。"""
    items = plan(lab)
    fingerprint = digest(items)
    write(lab / "plans" / (fingerprint + ".json"), items)
    model, tok = version(), codec()
    rows = []
    for item in items:
        case, turns = item["case"], item["history"]
        repo = lab / "sources" / case["repo"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(repo, case["revision"], root / "src-tree")
            raw, _, _ = _http(turns, case, 2, root)
            evidence = _budget(tok, raw)
            query_reads, _ = targeted(root / "src-tree", repo.name, case["query"], "", 0, tok)
            test_reads, trace = targeted(
                root / "src-tree", repo.name, case["query"], evidence, 2, tok
            )
            if trace.get("test") != "delivered":
                test_reads = query_reads
        for repeat in range(2):
            arms = [("query", query_reads), ("historical_test", test_reads)]
            for arm, reads in arms if not repeat else reversed(arms):
                answer = solve_and_judge(
                    repo,
                    item,
                    evidence,
                    model,
                    lab / "answers" / model[:12] / str(repeat),
                    reads,
                    tok,
                )
                rows.append(
                    {
                        "repo": repo.name,
                        "task": case["task"],
                        "revision": case["revision"],
                        "query": case["query"],
                        "repeat": repeat,
                        "arm": arm,
                        "old_revision": item["old_revision"],
                        "historical_nodes": len(turns),
                        "evidence_hash": digest(evidence),
                        "visible_pointer": raw.partition("[request=")[0][:600],
                        "trace": trace if arm == "historical_test" else {"fallback": "query"},
                        "read": [[r.path, r.symbol, r.first, len(r.lines)] for r in reads if r],
                        "test_nodes": case["nodes"],
                        "guard_nodes": item["guards"],
                        **answer,
                    }
                )
    write(
        output,
        {
            "model": model,
            "plan_sha256": fingerprint,
            "posthoc_source_visibility": visibility(lab, rows),
            "budgets": {"source": 256, "memory": 256, "output": 512},
            "rows": rows,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.lab.resolve(), args.output)
