"""用旧版观测守住已有行为，再用同一独立裁判重放冻结补丁。"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.contract_transfer import capture
from benchmarks.coding.edit_application import apply_edits
from benchmarks.coding.patch_audit import audit_patch
from benchmarks.coding.public_cases import checkout, git, independent_tests
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import excerpts, package_files
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError
from dmsa.memory import SourceRead, estimate_tokens, invariant_baseline, invariant_delta

DRIVER = Path(__file__).with_name("rollback_probe.py").resolve()
FIXTURE = "tests/bidict_test_fixtures.py"
HISTORICAL = "tests/test_bidict.py::test_one_object_per_item_in_both_directions"
FROZEN = Path(__file__).resolve().parents[1] / "results" / "public-dispatch-read.json"


def repeated(root, fixture, recipe, lab):
    """独立启动两次，校验历史样本并保留逐场景的原始快照。"""
    if (root / FIXTURE).read_bytes().replace(b"\r\n", b"\n") != fixture.replace(b"\r\n", b"\n"):
        raise DMSAError("wrong historical fixture")
    runs = []
    hashes = []
    example = {}
    elapsed = []
    for _ in range(2):
        started = perf_counter()
        proc = subprocess.run(
            [sys.executable, "-IB", str(DRIVER)], cwd=root, capture_output=True, timeout=20
        )
        elapsed.append(round((perf_counter() - started) * 1000))
        if proc.returncode:
            raise DMSAError(
                "rollback probe unavailable: " + proc.stderr.decode("utf8", "replace")[-300:]
            )
        data = json.loads(proc.stdout)
        rows = {
            f"{key}.{phase}.{check}": ok
            for key, phases in data.items()
            for phase, observation in phases.items()
            for check, ok in observation["checks"].items()
        }
        if len(data) != 100 or len(rows) != 650:
            raise DMSAError("incomplete rollback observation")
        key = digest(data)
        write(lab / "samples" / (key + ".json"), data)
        hashes.append(key)
        runs.append(rows)
        example = data["ordered.inverse.fresh.identical"]["rollback"]
    if hashes[0] != hashes[1]:
        raise DMSAError("raw rollback observations did not repeat")
    return runs, {
        "recipe": recipe,
        "sample": hashes[0],
        "repeats": len(runs),
        "local_probe_ms": elapsed,
        "index_before": example["before"]["order_index_keys"],
        "index_after": example["after"]["order_index_keys"],
    }


def suite(repo, rev, root, nodes):
    """收集完整逐例结果，拒绝缺席、跳过和收集失败。"""
    outcomes = {}
    code, detail = independent_tests(repo, rev, root, nodes, case_outcomes=outcomes)
    if code not in (0, 1) or not outcomes or set(outcomes.values()) - {"passed", "failed"}:
        raise DMSAError("judge unavailable: " + detail[-300:])
    return outcomes


def allowed(root, inputs, package):
    """用第十二轮的行号和同一父版重建允许编辑的代码。"""
    sources = excerpts(root, inputs["query"], package)
    for window in inputs["read"]["branches"]:
        read = SourceRead(**{**window, "lines": tuple(window["lines"])})
        lines = (root / read.path).read_text("utf8").splitlines()
        if tuple(lines[read.first - 1 : read.first - 1 + len(read.lines)]) != read.lines:
            raise DMSAError("frozen source window changed")
        sources[read.path] = sources.get(read.path, "") + "\n" + read.numbered
    return sources


def run(prior, frozen_answers, lab, output):
    """先固定并经 HTTP 取回父版基线，再应用候选，最后打开修复后的测试。"""
    old = json.loads(FROZEN.read_bytes())
    inputs = old["inputs"]
    plan = json.loads((prior / "plans" / (inputs["old_plan"] + ".json")).read_bytes())
    if digest(plan) != inputs["old_plan"] or digest(inputs) != old["plan"]:
        raise DMSAError("previous plan changed")
    case = plan["case"]
    repo = prior / "sources" / case["repo"]
    revision = case["revision"]
    fixture = git(repo, "show", revision + ":" + FIXTURE)
    ingredients = {
        "driver_sha256": hashlib.sha256(DRIVER.read_text("utf8").encode()).hexdigest(),
        "fixture_sha256": hashlib.sha256(fixture).hexdigest(),
        "python": sys.version.split()[0],
    }
    recipe = digest(ingredients)
    with tempfile.TemporaryDirectory() as tmp:
        parent = Path(tmp).resolve()
        checkout(repo, revision, parent)
        baseline, parent_trace = repeated(parent, fixture, recipe, lab)
    node = inputs["audit"]["node"]
    anchor = re.search(
        r"^historical_test_doc=(\S+) source_message=([a-f0-9]{64})$", inputs["history"], re.M
    )
    if not anchor or anchor[1] != node:
        raise DMSAError("missing frozen historical source")
    record = invariant_baseline(anchor[2], node, revision, recipe, baseline)

    def submit(raw):
        if anchor[0] not in raw.partition("[request=")[0].splitlines():
            raise DMSAError("historical source not retrieved")
        return [record.encode()]

    _, raw = capture(repo, revision, inputs["query"], followup=submit)
    expected = (
        f"historical_invariants={record.passed}/{record.total} recipe={record.recipe} "
        f"baseline={record.baseline} rev={revision} @"
    )
    prefix = raw.partition("[request=")[0]
    header = next(
        (s for s in prefix.splitlines() if re.fullmatch(re.escape(expected) + "[a-f0-9]{64}", s)),
        None,
    )
    if not header or anchor[0] not in prefix.splitlines():
        raise DMSAError("incomplete baseline from ordinary search")
    examples = [f"parent_failed_check={record.failing}", f"parent_passed_control={record.control}"]
    if not all(line in prefix.splitlines() for line in examples):
        raise DMSAError("paired historical observations not delivered")
    receipt_text = "\n".join([*examples, header]) + "\n"
    tokens = {
        "receipt_chars": len(receipt_text),
        "service_estimated_tokens": estimate_tokens(receipt_text),
        "new_model_calls": 0,
    }

    frozen = sorted(
        (r for r in old["rows"] if r["source"] == "branches" and r["format"] == "ranges"),
        key=lambda r: r["repeat"],
    )
    if [r["repeat"] for r in frozen] != [0, 1]:
        raise DMSAError("missing frozen drafts")
    rows = {}
    targets = {}
    for name, draft in [
        ("parent", None),
        *((f"draft_{r['repeat']}", r) for r in frozen),
        ("upstream", None),
    ]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            checkout(repo, case["task"] if name == "upstream" else revision, root)
            # 正控也只给父版样本；未来测试由下方裁判在检查结束后覆盖。
            (root / FIXTURE).write_bytes(fixture)
            if draft:
                sources = allowed(root, inputs, repo.name)
                reply = json.loads(
                    (
                        frozen_answers
                        / "answers"
                        / str(draft["repeat"])
                        / (draft["prompt_hash"] + ".json")
                    ).read_bytes()
                )["response"]
            trace = {}

            def check(stage, trace=trace):
                samples, observation = repeated(stage, fixture, recipe, lab)
                lost, gained = invariant_delta(record, recipe, baseline[0], samples)
                trace.update(
                    **observation, lost=lost, gained=gained, passed=sum(samples[0].values())
                )
                return f"parent check lost: {lost[0]} ({len(lost)} lost)" if lost else ""

            if draft:
                before = package_files(root, repo.name)
                gate = BehaviorCheck(check)
                status, detail = gate.apply(root, sources, reply)
                if status not in {"edited", "behavior_mismatch"} or not trace:
                    raise DMSAError("candidate could not be compared: " + detail)
                if status == "behavior_mismatch":
                    if package_files(root, repo.name) != before:
                        raise DMSAError("rejected patch changed source")
                    # 在同一干净工作树重新安装原补丁，给独立裁判测被拦补丁的真实后果。
                    if apply_edits(root, sources, reply)[0] != "edited":
                        raise DMSAError("original patch could not be replayed")
                if audit_patch(repo, revision, root, before, False)["patch"] != draft["patch"]:
                    raise DMSAError("raw answer did not reproduce frozen diff")
                trace.update(response_hash=digest(reply), edit_status=status)
            else:
                detail = check(root)
                trace["edit_status"] = "behavior_mismatch" if detail else "accepted_control"
            trace["progress_and_preservation"] = bool(trace["gained"] and not trace["lost"])
            cited = suite(repo, revision, root, [node, HISTORICAL])
            trace["parent_tests"] = dict(Counter(cited.values()))
            targets[name] = suite(repo, case["task"], root, case["nodes"])
            trace["independent_tests"] = dict(Counter(targets[name].values()))
            rows[name] = trace
    for name, outcomes in targets.items():
        base = targets["parent"]
        if base.keys() != outcomes.keys():
            raise DMSAError("unmatched target cases")
        rows[name]["recovered"] = sorted(
            k for k in base if base[k] == "failed" and outcomes[k] == "passed"
        )
        rows[name]["regressed"] = sorted(
            k for k in base if base[k] == "passed" and outcomes[k] == "failed"
        )
    for draft in frozen:
        row = rows[f"draft_{draft['repeat']}"]
        if any(row[k] != draft[k] for k in ("regressed", "recovered")):
            raise DMSAError("independent judge did not reproduce")
    if (
        rows["upstream"]["independent_tests"].get("failed")
        or rows["parent"]["sample"] != parent_trace["sample"]
    ):
        raise DMSAError("independent controls unavailable")
    write(
        output,
        {
            "task": case["task"],
            "revision": revision,
            "previous_plan": old["plan"],
            "ingredients": ingredients,
            "source": anchor[0],
            "search_receipt": header,
            "search_examples": examples,
            "token_audit": tokens,
            "parent_tests": [node, HISTORICAL],
            "rows": rows,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("prior", "frozen_answers", "lab", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    run(
        args.prior.resolve(),
        args.frozen_answers.resolve(),
        args.lab.resolve(),
        args.output.resolve(),
    )
