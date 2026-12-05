"""独立仓验收、冻结读取和样本不足时的回退。"""

import json

import pytest

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import OfflineRSIError
from dmsa.gradient.release import evaluate, load_frozen
from dmsa.gradient.task_gate import TaskGateReport
from dmsa.memory import CodingMemory


def trials():
    rows = []
    for repo in ("dev", "a", "b"):
        for task in range(4):
            rows.append(
                {
                    "split": "dev" if repo == "dev" else "holdout",
                    "repo": repo,
                    "task": str(task),
                    "kind": "feature" if task < 2 else "bug",
                    "noise": "relevant",
                    "seed": 1,
                    "policy": "w",
                    "revision": "abc",
                    "model": "local",
                    "test_hash": "tests",
                    "history_hash": "history",
                    "baseline_exit": 0 if task < 2 else 1,
                    "candidate_exit": 0,
                    "baseline_tokens": 100,
                    "candidate_tokens": 100,
                    "add_delta_ms": 0,
                    "search_delta_ms": 0,
                }
            )
    rows.extend([{**row, "noise": "noisy"} for row in rows])
    return {"rows": rows, "policies": {"w": {"diagnostic_weight": 0.4}}}


def test_release_gate_frozen_new_user_and_restart(tmp_path):
    report = evaluate(trials())
    assert report["status"] == "released"
    out = tmp_path / "release.json"
    out.write_text(json.dumps(report))
    policy = load_frozen(str(out))
    mem = CodingMemory(tmp_path / "db")
    for user in ("u", "previously-unseen"):
        rsi = IntegratedRSI(mem, frozen=policy)
        assert rsi.evolve(user)["status"] == "frozen"
        assert rsi.search("bug", user, 100)["policy_version"] == report["version"]
    mem.close()
    report["policy"]["diagnostic_weight"] = 1
    out.write_text(json.dumps(report))
    with pytest.raises(OfflineRSIError):
        load_frozen(str(out))


def test_gate_rejects_regression_missing_or_leaky_trials():
    data = trials()
    assert not TaskGateReport(0, 0, 0, (), ()).passed
    assert evaluate({"rows": [], "policies": {}})["status"] == "insufficient_support"
    for row in data["rows"]:
        row["candidate_exit"] = 1
    assert evaluate(data)["status"] == "rejected"
    data["rows"][0]["repo"] = "a"
    with pytest.raises(OfflineRSIError):
        evaluate(data)


def test_noisy_features_can_veto_32_bug_rescues():
    data = trials()
    for row in list(data["rows"]):
        if row["split"] != "holdout":
            continue
        if (row["kind"], row["noise"]) == ("feature", "noisy"):
            row["candidate_exit"] = 1
        if row["kind"] == "bug":
            for suffix in ("b2", "b3", "b4"):
                data["rows"].append({**row, "task": row["task"] + suffix})
    result = evaluate(data)
    assert result["bug_net"] == 32
    assert result["lower"] > 0
    assert result["feature_lower"] == 0
    assert result["noisy_feature_lower"] == -1
    assert result["slices"]["feature/noisy"] == {
        "rescued": 0,
        "harmed": 4,
        "unchanged": 0,
        "paired": 4,
    }
    assert result["status"] == "rejected"
    assert "version" not in result


def test_noisy_bugs_can_veto_relevant_rescues_and_need_independent_support():
    data = trials()
    rows = [r for r in data["rows"] if r["split"] == "dev" or r["kind"] == "feature"]
    for repo in ("a", "b"):
        for i in range(16):
            for noise in ("relevant", "noisy"):
                rows.append(
                    {
                        **rows[0],
                        "split": "holdout",
                        "repo": repo,
                        "task": f"bug{i}",
                        "kind": "bug",
                        "noise": noise,
                        "baseline_exit": int(noise == "relevant" or i >= 2),
                        "candidate_exit": int(noise == "noisy"),
                    }
                )
    data["rows"] = rows
    result = evaluate(data)
    assert result["bug_net"] == 28
    assert result["noisy_bug_lower"] < -result["noisy_bug_regression_limit"]
    assert result["status"] == "rejected"
    assert "version" not in result
    data["rows"] = [r for r in rows if (r["repo"], r["kind"]) != ("a", "bug")]
    assert evaluate(data)["status"] == "insufficient_support"


def test_chain_tournament_chooses_on_pilot_only():
    from benchmarks.coding.chain_selection import selection
    from dmsa.errors import DMSAError

    def report(prefix, winner):
        original = [r for r in trials()["rows"] if r["split"] == "holdout"]
        gates = [{**r, "repo": prefix + r["repo"]} for r in original]
        receipts = []
        for r in gates:
            for arm in ("fixed", "entry", "pair"):
                receipts.append(
                    {
                        **r,
                        "arm": arm,
                        "test_exit": 0 if arm == winner else r["baseline_exit"],
                        "source_tokens": 256,
                        "evidence_tokens": 256,
                        "input_tokens": 90,
                        "output_tokens": 10,
                        "add_ms": 0,
                        "search_ms": 0,
                    }
                )
        return {
            "gate_rows": gates,
            "receipts": receipts,
            "model": "m",
            "code_sha256": "c",
            "source_budget": 256,
            "history_budget": 256,
            "output_limit": 512,
        }

    pilot, final = report("dev-", "entry"), report("new-", "pair")
    decision = selection(pilot, final)
    assert decision["chosen"] == "entry"
    assert decision["status"] == "rejected"
    with pytest.raises(DMSAError, match="mismatched"):
        selection(pilot, {**final, "model": "other"})
