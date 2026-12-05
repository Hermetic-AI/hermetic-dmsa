"""在全部模型回答冻结后，用同一父版旧测试与独立上游用例判断补丁得失。"""

import json
import tempfile
from pathlib import Path

from benchmarks.coding.edit_application import apply_edits
from benchmarks.coding.public_cases import candidate, checkout
from benchmarks.coding.public_replay import digest
from benchmarks.coding.rollback_trials import suite
from benchmarks.coding.sequence_history import TEST, samples, verdict
from dmsa.errors import DMSAError


def judge_answers(repo, plan, registrations, answers, observations, retries):
    """逐题记录所提补丁与已接受补丁的表现，父版原有失败单独记账。"""
    output = {}
    for name, task in plan.items():
        turns = answers[name]
        results = {}
        descriptor = candidate(repo, task["task"], "bug")
        if not descriptor["nodes"] or descriptor["revision"] != task["revision"]:
            raise DMSAError("missing independent task or wrong parent")
        for arm in ("parent", "upstream", "first", *retries):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, task["task"] if arm == "upstream" else task["revision"], root)
                result = {}
                if arm in turns:
                    key, raw = turns[arm]
                    report = observations[name][arm]
                    answer = raw.get("expanded", raw["response"])
                    status, _ = apply_edits(root, task["sources"], answer)
                    result.update(
                        report,
                        prompt_hash=key,
                        response_hash=digest(raw["response"]),
                        extra_call=key != turns["first"][0],
                        input_tokens=raw["prompt_eval_count"],
                        output_tokens=raw["eval_count"],
                        total_output_tokens=raw["eval_count"]
                        + (turns["first"][1]["eval_count"] if key != turns["first"][0] else 0),
                        proposed_edit=status,
                        proposed_patch=json.loads(answer)["edits"] if status == "edited" else [],
                    )
                else:
                    record, parent, base = registrations[name]
                    observed, runs = samples(root, name)
                    result.update(verdict(record, parent, base, observed, runs))
                old = suite(repo, task["revision"], root, [TEST])
                targets = suite(repo, task["task"], root, descriptor["nodes"])
                result.update(old_tests=old, target_tests=targets)
                results[arm] = result
        base = results["parent"]["target_tests"]
        previous = results["parent"]["old_tests"]
        if (
            "failed" not in base.values()
            or "failed" in results["upstream"]["target_tests"].values()
            or results["upstream"]["state"] != "verified"
            or any(
                r["target_tests"].keys() != base.keys() or r["old_tests"].keys() != previous.keys()
                for r in results.values()
            )
        ):
            raise DMSAError("independent controls unavailable")
        for r in results.values():
            r["old_regressed"] = [
                k for k, v in previous.items() if v == "passed" and r["old_tests"][k] != "passed"
            ]
            if "application" in r:
                passed = not r["old_regressed"] and all(
                    v == "passed" for v in r["target_tests"].values()
                )
                r["false_reject"] = r["application"] == "behavior_mismatch" and passed
                r["false_accept"] = r["application"] == "edited" and not passed
                r["accepted_pass"] = r["application"] == "edited" and passed
            r["regressed"] = [
                k for k in base if base[k] == "passed" and r["target_tests"][k] == "failed"
            ]
            r["recovered"] = [
                k for k in base if base[k] == "failed" and r["target_tests"][k] == "passed"
            ]
        output[name] = {
            "task": task["task"],
            "query": task["query"],
            "revision": task["revision"],
            "source": task["quote"],
            "node": task["node"],
            "receipt": task["header"],
            "rows": results,
        }
    return output
