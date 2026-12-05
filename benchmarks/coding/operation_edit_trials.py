"""固定四题和源码预算，分别开关类型化历史检索与单函数语句编辑。"""

import argparse
import json
import re
import tempfile
from dataclasses import asdict
from pathlib import Path

from benchmarks.coding.chain_http import _http
from benchmarks.coding.chain_read import targeted
from benchmarks.coding.chain_trials import _budget
from benchmarks.coding.execution_read_trials import freeze, locations
from benchmarks.coding.history_judge import solve_and_judge
from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_replay import BUDGET, codec, digest
from benchmarks.coding.public_solver import package_files, version
from benchmarks.coding.source_read_trials import read_window, write
from benchmarks.coding.test_execution_read import pointer, probe, traced_reads
from benchmarks.coding.test_history_trials import old_suite
from dmsa.errors import DMSAError
from dmsa.memory import SourceRead
from dmsa.memory.kernel.historical_test import copy_subject, matching_call, requested_copy

RESULTS = Path(__file__).parents[1] / "results"


def _operations(root, repo, evidence):
    origin = pointer(root, evidence)
    labels = set()
    if origin is None:
        return {"node": None, "calls": []}
    status, _, _ = probe(
        root, origin[0], package_files(root, repo.name), observed_operations=labels
    )
    return {"node": origin[0], "status": status, "calls": sorted(labels)}


def _changed_history(repo, item, root, evidence, tok):
    case, query = item["case"], item["case"]["query"]
    turns = old_suite(repo, item["old_revision"], observe_operations=True)
    expected = {t["request_id"]: t["messages"][0]["content"] for t in item["history"]}
    plain = {
        t["request_id"]: t["messages"][0]["content"].partition("\nobserved_operations=")[0]
        for t in turns
    }
    if plain != expected:
        raise DMSAError("historical test outcomes differ from frozen manifest")
    groups = [
        t["messages"][0]["content"].partition("\nobserved_operations=")[2].split(",") for t in turns
    ]
    wanted, subject = requested_copy(query), copy_subject(query)
    with tempfile.TemporaryDirectory() as tmp:
        raw, _, _ = _http(turns, case, 2, Path(tmp))
    new = _budget(tok, raw)
    base, _ = targeted(root, repo.name, query, new, 2, tok)
    reads, trace = traced_reads(root, repo.name, query, new, base, tok)
    current = _operations(root, repo, new)
    old_current = _operations(root, repo, evidence)
    claim = re.search(
        r"^historical_operation=(\S+) @([a-f0-9]{64})$", new.partition("[request=")[0], re.M
    )
    origin = pointer(root, new)
    if claim and (not origin or claim[2] != origin[1] or claim[1] not in current["calls"]):
        raise DMSAError("current test no longer substantiates the observed historical call")
    return (
        new,
        reads,
        {
            "history_sha256": digest(turns),
            "ancestor": item["old_revision"],
            "passing_nodes": len(turns),
            "operation": wanted,
            "subject": subject,
            "operation_nodes": sum(bool(matching_call(g, wanted, "")) for g in groups),
            "operation_subject_nodes": sum(bool(matching_call(g, wanted, subject)) for g in groups),
            "prior_current": old_current,
            "selected_current": current,
            "historical_claim": claim[1] if claim else None,
            "read_status": trace["status"],
            "executed_inside_operation": trace.get("executed", {}) if claim else {},
        },
    )


def run(lab, prior, scratch, output, replay_report=None):
    """先冻结输入，再在全新检出中生成补丁，分别记录目标、既有测试和补丁原文。"""
    previous = json.loads((RESULTS / "public-test-history-transfer.json").read_bytes())
    r7 = json.loads((RESULTS / "public-execution-read.json").read_bytes())
    items = json.loads((lab / "plans" / (previous["plan_sha256"] + ".json")).read_bytes())
    saved = json.loads((prior / "plans" / (r7["read_plan_sha256"] + ".json")).read_bytes())
    model, tok = version(), codec()
    if (
        digest(items) != previous["plan_sha256"]
        or digest(saved) != r7["read_plan_sha256"]
        or model != r7["model"]
        or previous["model"] != model
    ):
        raise DMSAError("frozen manifests or local model mismatch")
    pinned = {r["task"]: r for r in saved}
    prior_rows = {
        r["task"]: r for r in r7["rows"] if r["arm"] == "test_and_execution" and not r["repeat"]
    }
    if replay_report:
        metadata = json.loads(replay_report.read_bytes())
        fingerprint = metadata["plan"]
        if (
            not re.fullmatch(r"[0-9a-f]{64}", fingerprint)
            or metadata["prior_plan"] != r7["read_plan_sha256"]
            or model != metadata["model"]
        ):
            raise DMSAError("incompatible source plan")
        sealed = json.loads((scratch / "plans" / (fingerprint + ".json")).read_bytes())
        if digest(sealed) != fingerprint or [s["task"] for s in sealed] != [
            i["case"]["task"] for i in items
        ]:
            raise DMSAError("source plan digest or tasks changed")
        prepared = []
        for item, snapshot in zip(items, sealed, strict=True):
            arms = {
                name: (
                    v["evidence"],
                    [
                        SourceRead(**{**r, "lines": tuple(r["lines"])}) if r else None
                        for r in v["reads"]
                    ],
                )
                for name, v in snapshot["arms"].items()
            }
            prepared.append((lab / "sources" / item["case"]["repo"], item, arms))
        evaluate(
            prepared,
            metadata["stages"],
            fingerprint,
            r7["read_plan_sha256"],
            model,
            tok,
            scratch,
            output,
        )
        return
    prepared, stages = [], []
    for item, old, arms, _, _ in freeze(lab, items, previous, tok, pinned):
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        reads = arms["test_and_execution"]
        received = prior_rows[case["task"]]
        if (
            digest(old) != received["evidence_hash"]
            or digest(read_window(tok, "\n".join(r.text for r in reads if r)))
            != received["window_hash"]
        ):
            raise DMSAError("baseline prompt inputs changed")
        candidates = {"old": (old, reads)}
        stage = {"task": case["task"], "query": case["query"], "parent": case["revision"]}
        if requested_copy(case["query"]):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, case["revision"], root)
                new, new_reads, audit = _changed_history(repo, item, root, old, tok)
            candidates["observed"] = (new, new_reads)
            stage.update(audit)
        else:
            candidates["observed"] = candidates["old"]
        stages.append(stage)
        prepared.append((repo, item, candidates))
    sealed = [
        {
            "task": item["case"]["task"],
            "arms": {
                name: {"evidence": ev, "reads": [asdict(r) if r else None for r in reads]}
                for name, (ev, reads) in candidates.items()
            },
        }
        for _, item, candidates in prepared
    ]
    fingerprint = digest(sealed)
    write(scratch / "plans" / (fingerprint + ".json"), sealed)
    evaluate(prepared, stages, fingerprint, r7["read_plan_sha256"], model, tok, scratch, output)


def evaluate(prepared, stages, fingerprint, prior_plan, model, tok, scratch, output):
    """只将冻结的查询、历史和源码窗口交给解题器，按组独立执行测试。"""
    rows = []
    for repo, item, candidates in prepared:
        case = item["case"]
        for repeat in range(2):
            conditions = [(history, scoped) for history in candidates for scoped in (False, True)]
            for history, scoped in conditions if not repeat else reversed(conditions):
                evidence, reads = candidates[history]
                answer = solve_and_judge(
                    repo,
                    item,
                    evidence,
                    model,
                    scratch / "answers" / str(repeat),
                    reads,
                    tok,
                    scoped=scoped,
                    audit=True,
                )
                rows.append(
                    {
                        "task": case["task"],
                        "repo": repo.name,
                        "repeat": repeat,
                        "history": history,
                        "scoped": scoped,
                        "evidence_hash": digest(evidence),
                        "window_hash": digest(
                            read_window(tok, "\n".join(r.text for r in reads if r))
                        ),
                        "read": locations(reads),
                        "test_nodes": case["nodes"],
                        "guard_nodes": item["guards"],
                        **answer,
                    }
                )
    write(
        output,
        {
            "model": model,
            "prior_plan": prior_plan,
            "plan": fingerprint,
            "source_budget": BUDGET,
            "memory_budget": BUDGET,
            "output_limits": [256, 256],
            "stages": stages,
            "rows": rows,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("lab", "prior", "scratch", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--replay-report", type=Path)
    args = parser.parse_args()
    run(
        args.lab.resolve(),
        args.prior.resolve(),
        args.scratch.resolve(),
        args.output.resolve(),
        args.replay_report,
    )
