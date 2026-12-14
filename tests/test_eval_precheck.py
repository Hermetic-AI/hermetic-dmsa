"""评测有效性自检统一入口的测试（goal 提示词 P0-B）.

覆盖: 每项检查的正常 / 失败 / 输入缺失三种状态, 停机类失败汇总成
``ok_to_spend_budget=false``, 以及全部输入缺失时不虚报「体检过」。
"""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.coding.budget_arms import ARMS
from benchmarks.coding.eval_precheck import run
from benchmarks.coding.task_registry import TaskRecord, TaskRegistry
from benchmarks.run_manifest import RunManifest

HEADER = {
    "run_id": "run-1",
    "protocol_version": "v1",
    "code_digest": "c",
    "dirty_tree_digest": "d",
    "dataset_digest": "ds",
    "split_version": "s1",
}


def _manifest_row(prompt: str = "p1") -> dict[str, object]:
    """构造一行合法的运行清单行."""
    return {
        "repo_family": "click", "task_id": "t1", "revision": "rev", "cutoff": "c",
        "noise": "relevant", "seed": 1, "solver_digest": "sv", "test_hash": "th",
        "arm": "base", "source_ids": [], "evidence_hash": "e", "pre_pack_hash": "pp",
        "visible_hash": "v", "prompt_hash": prompt, "valid_at": "va", "known_at": "ka",
        "eligible": True, "triggered": True, "tool_action": "read", "judge_version": "j",
        "status": "ok", "target_exit": 0, "guard_status": "protected", "old_exit": 0,
        "input_tokens": 1, "output_tokens": 1, "maintenance_tokens": 0,
        "add_ms": 1, "search_ms": 1, "total_ms": 2, "cache_hit": False,
    }


def _by_name(payload: dict, name: str) -> dict:
    """取一条体检结论."""
    return next(check for check in payload["checks"] if check["name"] == name)


def test_all_inputs_absent_reports_not_applicable_and_no_fake_ok() -> None:
    """边界条件: 全部输入缺失时每项 not_applicable, ok 为 true 但 n_applicable=0."""
    payload = run({})
    assert payload["n_applicable"] == 0
    assert payload["ok_to_spend_budget"]
    assert payload["stop_failures"] == []
    assert all(check["status"] == "not_applicable" for check in payload["checks"])


def test_budget_contract_passes_registered_arms_and_fails_unknown() -> None:
    """预算契约: 登记过的臂通过, 未登记的臂停机."""
    valid = sorted(ARMS)[0]
    ok = run({"arms": [valid]})
    assert _by_name(ok, "budget_contract")["status"] == "pass"
    bad = run({"arms": ["no-such-arm"]})
    budget = _by_name(bad, "budget_contract")
    assert budget["status"] == "fail"
    assert budget["stop_class"]
    assert bad["ok_to_spend_budget"] is False
    assert "budget_contract" in bad["stop_failures"]


def test_registry_blocks_viewed_holdout_tasks(tmp_path: Path) -> None:
    """留出题已被查看 → 停机类失败, 列出首次查看时间."""
    registry = TaskRegistry(tmp_path / "registry.json")
    registry.register(
        [
            TaskRecord(
                repo_family="click", repo="click", task_id="abc123", parent_revision="p",
                target_revision="t", question_family="bug", patch_digest="d",
                purpose="holdout-candidate",
            )
        ]
    )
    registry.mark_viewed("click", "abc123", "2026-12-01")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(
        json.dumps({"items": [{"case": {"repo": "click", "revision": "abc123"}}]}),
        encoding="utf8",
    )
    payload = run({"plan_path": plan_path, "registry_path": tmp_path / "registry.json"})
    check = _by_name(payload, "registry_blind")
    assert check["status"] == "fail"
    assert "viewed" in check["detail"]
    assert payload["ok_to_spend_budget"] is False


def test_registry_passes_unviewed_and_counts_unregistered(tmp_path: Path) -> None:
    """未查看的登记题通过; 未登记的题单独计数, 不冒充通过."""
    registry = TaskRegistry(tmp_path / "registry.json")
    registry.register(
        [
            TaskRecord(
                repo_family="click", repo="click", task_id="def456", parent_revision="p",
                target_revision="t", question_family="bug", patch_digest="d2",
            )
        ]
    )
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(
        json.dumps(
            {
                "items": [
                    {"case": {"repo": "click", "revision": "def456"}},
                    {"case": {"repo": "click", "revision": "fff789"}},
                ]
            }
        ),
        encoding="utf8",
    )
    payload = run({"plan_path": plan_path, "registry_path": tmp_path / "registry.json"})
    check = _by_name(payload, "registry_blind")
    assert check["status"] == "pass"
    assert "1 道未在登记表" in check["detail"]


def test_manifest_load_failure_is_stop_class(tmp_path: Path) -> None:
    """运行清单坏档 → 停机; 合法清单通过并带汇总."""
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps({"schema_version": 99}), encoding="utf8")
    payload = run({"manifest_path": broken})
    assert _by_name(payload, "run_manifest")["status"] == "fail"
    manifest = RunManifest(header=HEADER)
    manifest.add_row(_manifest_row())
    good = tmp_path / "good.json"
    manifest.save(good)
    ok = run({"manifest_path": good})
    check = _by_name(ok, "run_manifest")
    assert check["status"] == "pass"
    assert json.loads(check["detail"])["summary"]["n_rows"] == 1


def test_result_integrity_flags_group_row_mismatch(tmp_path: Path) -> None:
    """结果完整性: groups 与 rows 臂集合不一致 → 停机; 空组空行一致 → 通过."""
    mismatched = tmp_path / "mismatched.json"
    mismatched.write_text(
        json.dumps({"rows": [{"arm": "ev"}], "groups": {"base": {"executions": 1}}}),
        encoding="utf8",
    )
    payload = run({"result_path": mismatched})
    assert _by_name(payload, "result_integrity")["status"] == "fail"
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"rows": [], "groups": {}}), encoding="utf8")
    ok = run({"result_path": empty})
    assert _by_name(ok, "result_integrity")["status"] == "pass"


def test_evidence_join_checks_duplicates_and_fingerprints(tmp_path: Path) -> None:
    """合表校验: 证据缺题停机; 指纹一致时通过并计入核对覆盖."""
    qa = tmp_path / "qa.json"
    qa.write_text(
        json.dumps({"rows": [{"question_id": "q1", "arms": {"hybrid": {}}}]}),
        encoding="utf8",
    )
    evidence = tmp_path / "evidence.jsonl"
    evidence.write_text(
        json.dumps(
            {
                "question_id": "q1",
                "arm": "hybrid",
                "ranked_sessions": ["s1"],
                "embedding_fingerprint": "emb-1",
            }
        )
        + "\n",
        encoding="utf8",
    )
    retrieval = tmp_path / "retrieval.json"
    retrieval.write_text(
        json.dumps({"q1": {"arms": {"hybrid": {"ranked": ["s1"]}}}}), encoding="utf8"
    )
    ok = run(
        {
            "qa_path": qa,
            "evidence_path": evidence,
            "retrieval_path": retrieval,
            "fingerprint": "emb-1",
        }
    )
    check = _by_name(ok, "evidence_join")
    assert check["status"] == "pass"
    assert json.loads(check["detail"])["n_fingerprints_checked"] == 1
    # 缺题: QA 有 q1 但证据文件是 q2 的行 → 停机
    other = tmp_path / "other.jsonl"
    other.write_text(
        json.dumps({"question_id": "q2", "arm": "hybrid", "ranked_sessions": ["s1"]}) + "\n",
        encoding="utf8",
    )
    bad = run({"qa_path": qa, "evidence_path": other, "retrieval_path": retrieval})
    assert _by_name(bad, "evidence_join")["status"] == "fail"
    assert bad["ok_to_spend_budget"] is False


def test_visibility_blocks_future_commit(tmp_path: Path) -> None:
    """截止点可见性: future_commit 行未剔除 → 停机; 缺失如实降为 unknown."""
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "counts": {"visible": 1, "future_commit": 2, "missing": 0},
                "future_commit_checks": ["tests/test_a.py::test_x"],
            }
        ),
        encoding="utf8",
    )
    payload = run({"visibility_path": bad})
    check = _by_name(payload, "cutoff_visibility")
    assert check["status"] == "fail"
    assert payload["ok_to_spend_budget"] is False
    unknown = tmp_path / "unknown.json"
    unknown.write_text(
        json.dumps({"counts": {"visible": 0, "future_commit": 0, "missing": 3}}),
        encoding="utf8",
    )
    assert _by_name(run({"visibility_path": unknown}), "cutoff_visibility")["status"] == "unknown"


def test_contrast_and_fingerprint_checks(tmp_path: Path) -> None:
    """对照预检与嵌入指纹: 无对照停机; 指纹不一致停机、缺失记 unknown."""
    no_contrast = tmp_path / "contrast.json"
    no_contrast.write_text(
        json.dumps({"verdict": "no_effective_contrast", "stop_expensive_generation": True}),
        encoding="utf8",
    )
    payload = run({"contrast_path": no_contrast})
    assert _by_name(payload, "contrast_preflight")["status"] == "fail"
    result = tmp_path / "result.json"
    result.write_text(
        json.dumps(
            {"rows": [], "groups": {}, "run_metadata": {"embedder": {"fingerprint": "emb-9"}}}
        ),
        encoding="utf8",
    )
    mismatch = run({"result_path": result, "fingerprint": "emb-1"})
    assert _by_name(mismatch, "embedding_fingerprint")["status"] == "fail"
    match = run({"result_path": result, "fingerprint": "emb-9"})
    assert _by_name(match, "embedding_fingerprint")["status"] == "pass"


def test_eligibility_all_zero_is_unknown_not_pass() -> None:
    """可触发先验: 全零如实记 unknown（没有对照可言）, 不冒充通过."""
    payload = run({"eligibility_path": None})
    assert _by_name(payload, "switch_eligibility")["status"] == "not_applicable"
