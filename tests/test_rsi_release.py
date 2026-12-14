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


def test_swapped_noise_direction_pairing_with_changed_test_hash_rejects():
    """反例一（方案 §2.6）: 同题更换代码版本与测试哈希必须拒绝配对.

    同一 (repo, task, seed) 的两个噪声臂版本或测试哈希不一致时, 翻转不是
    同一对照的结果; 历史哈希允许随噪声变化, 不参与完整性判定。
    """
    data = trials()
    for row in data["rows"]:
        if row["split"] == "holdout" and row["noise"] == "noisy":
            row.update(revision="different", test_hash="other")
    result = evaluate(data)
    assert result["status"] == "insufficient_support"
    assert result["missing_support"] == ["pairing_integrity"]
    assert result["pairing_mismatch"]
    assert "version" not in result


def test_frozen_manifest_whole_task_gap_blocks_release():
    """反例三（方案 §2.6）: 冻结清单上整题缺席留出组时阻断发布判断.

    提供冻结清单时逐项核对; 缺席任务单列报告。清单全部在册时发布判断不受影响;
    未提供清单的行为保持原样。
    """
    data = trials()
    frozen = [
        {"repo": "a", "task": task}
        for task in ("0", "1", "2", "3")
    ] + [{"repo": "b", "task": task} for task in ("0", "1", "2", "3")]
    data["frozen_holdout"] = [*frozen, {"repo": "c", "task": "ghost"}]
    result = evaluate(data)
    assert result["status"] == "insufficient_support"
    assert result["missing_support"] == ["frozen_task_missing"]
    assert result["frozen_task_missing"] == ["c/ghost"]
    data["frozen_holdout"] = frozen
    released = evaluate(data)
    assert released["status"] == "released"
    assert released["frozen_manifest_expected"] == 8
    assert evaluate(trials())["status"] == "released"  # 未提供清单时行为不变


def test_relevant_bug_harms_cannot_hide_behind_noisy_rescues():
    """反例二（方案 §2.6）: bug/relevant 定向退步不再被整体净增遮住.

    bug/relevant 带坏 4/32（其余不变）, bug/noisy 救回 32/32: 旧规则下整体
    净增与三个旧子组下界全部通过而发布; 新规则为 bug/relevant 增加与其他
    子组对称的退步保护后必须拒绝。
    """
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
                        # relevant: 前两题基线本来通过、候选失败(带坏), 其余不变;
                        # noisy: 基线全部失败、候选全部通过(救回 32/32).
                        "baseline_exit": int(noise == "noisy" or i >= 2),
                        "candidate_exit": int(noise == "relevant"),
                    }
                )
    data["rows"] = rows
    result = evaluate(data)
    assert result["bug_net"] == 28
    assert result["slices"]["bug/relevant"]["harmed"] == 4
    assert result["slices"]["bug/noisy"]["rescued"] == 32
    assert result["bug_relevant_lower"] < -result["bug_relevant_regression_limit"]
    assert result["status"] == "rejected"
    assert "version" not in result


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
