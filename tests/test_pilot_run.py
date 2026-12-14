"""机制预试验执行器与入口的测试（goal 提示词 P1-A）.

验收: 补读只按当前版本解析; 预算按「真的调用过模型的首轮」计数并在上限处停;
已有回执跳过; 题目绑定与准备摘要对不上时拒绝运行; 运行清单满足字段契约。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from benchmarks.coding import mechanism_pilot as mp
from benchmarks.coding import pilot_execute as pe
from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.result_integrity import audit

ITEM = {
    "case": {"repo": "demo", "task": "t1", "revision": "rev", "query": "q", "nodes": ["n"]},
    "history": [{"request_id": "abc", "session_id": "abc", "messages": []}],
}
SUPPLY = {
    "group": "rules",
    "digest": "d",
    "pre_window_digest": "p",
    "n_hits": 2,
    "n_check_executed": 0,
    "ledger": {"stages": {"h1": "delivered"}, "per_stage": {"retrieved": 2, "delivered": 1}},
    "verification": None,
    "reread": {"unit": None, "target": None},
}


def row(arm: str, passed: bool, fresh: int = 1, prompt: str | None = None) -> dict[str, Any]:
    """一条带供给摘要的回执。"""
    return {
        "repo": "demo",
        "task": "t1",
        "kind": "bug",
        "revision": "rev",
        "arm": arm,
        "status": "ok",
        "pass": passed,
        "judged": True,
        "edit_status": "edited",
        "prompt_hashes": [prompt or f"p-{arm}"],
        "fresh_generations": fresh,
        "cache_hit": fresh == 0,
        "input_tokens": 10,
        "output_tokens": 5,
        "test_exit": 0 if passed else 1,
        "guard_status": "protected" if passed else "not_run",
        "old_exit": 0 if passed else None,
        "evidence_digest": "d",
        "supply": SUPPLY,
        "reread": {"resolved": False},
    }


def task(index: int = 0) -> dict[str, Any]:
    """一条准备结果里的逐题行。"""
    return {
        "index": index,
        "repo": "demo",
        "task": f"t{index + 1}",
        "supplies": {"nomem": SUPPLY, "raw": SUPPLY},
    }


def test_reread_resolves_target_in_current_checkout(tmp_path: Path) -> None:
    """正常 / 边界: (路径, 符号) 在当前检出里存在才补读; 没有目标或路径不存在返回 None。"""
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "core.py").write_text("def load(key):\n    return key\n", encoding="utf8")
    tok = SimpleNamespace(encode=lambda text: SimpleNamespace(ids=list(range(len(text)))))
    read = pe.reread(tmp_path, "demo", "load key", ("demo/core.py", "load"), tok)
    assert read is not None
    assert read.path == "demo/core.py"
    assert read.symbol == "load"
    assert pe.reread(tmp_path, "demo", "q", None, tok) is None
    assert pe.reread(tmp_path, "demo", "q", ("demo/gone.py", "load"), tok) is None


def test_first_round_spent_counts_only_real_generations() -> None:
    """正常路径: 缓存命中的行不算首轮生成。"""
    assert (
        pe.first_round_spent(
            [row("a", True, fresh=1), row("b", True, fresh=0), row("c", True, fresh=2)]
        )
        == 2
    )
    assert pe.first_round_spent([]) == 0


def test_run_rows_skips_existing_and_stops_at_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """边界条件: 已有回执直接读回; 首轮生成累计到上限即停, 之后的行不再执行。"""
    exp = tmp_path / "exp"
    tasks = [task(0), task(1)]
    for index, arm in ((0, "nomem"), (0, "raw")):
        path = pe.receipt_path(exp, tasks[index], arm)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row(arm, True, fresh=1)), encoding="utf8")
    calls: list[str] = []

    def fake(
        item: object, repo: object, arm: str, *args: object, **kwargs: object
    ) -> dict[str, Any]:
        calls.append(arm)
        return row(arm, False, fresh=1)

    monkeypatch.setattr(pe, "execute", fake)
    rows, exhausted = pe.run_rows(
        [ITEM, ITEM],
        tasks,
        {"demo": tmp_path},
        {(1, "nomem"): "", (1, "raw"): ""},
        ["nomem", "raw"],
        model="m",
        tokenizer=None,
        exp=exp,
        max_first_round=3,
    )
    assert calls == ["nomem"]
    assert exhausted
    assert pe.first_round_spent(rows) == 3
    assert pe.receipt_path(exp, tasks[1], "nomem").exists()


def test_check_plan_binding_rejects_changed_tasks(tmp_path: Path) -> None:
    """异常路径: 回执清单的题与冻结计划不一致时拒绝运行。"""
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"items": [{**ITEM, "history_hash": "h"}]}), encoding="utf8")
    mp.check_plan_binding(plan, [{**ITEM, "history_hash": "h"}])
    with pytest.raises(PilotError, match="differ from the frozen pilot plan"):
        mp.check_plan_binding(plan, [{**ITEM, "history_hash": "other"}])
    swapped = {**ITEM, "case": {**ITEM["case"], "task": "t2"}, "history_hash": "h"}
    with pytest.raises(PilotError, match="differ from the frozen pilot plan"):
        mp.check_plan_binding(plan, [swapped])


def test_check_prepared_detects_drift(tmp_path: Path) -> None:
    """正常 / 异常: 重算摘要与已落盘的准备一致才放行; 没落盘过就落盘。"""
    prepared = {"tasks": [task()]}
    mp.check_prepared(tmp_path, "t", prepared)
    assert (tmp_path / "pilot-prepare-t.json").exists()
    mp.check_prepared(tmp_path, "t", {"tasks": [task()]})
    drifted = {"tasks": [{**task(), "supplies": {"nomem": {**SUPPLY, "digest": "changed"}}}]}
    with pytest.raises(PilotError, match="differ from the saved preparation"):
        mp.check_prepared(tmp_path, "t", drifted)


def test_manifest_row_satisfies_the_field_contract() -> None:
    """正常路径: 一条回执展开成清单行后通过字段契约校验, 试验类型如实标记。"""
    manifest = mp.build_manifest([row("nomem", True)], [ITEM], "model", ["nomem"])
    stored = manifest.rows[0]
    assert stored["trial_kind"] == "independent"
    assert stored["visible_hash"] == "d"
    assert stored["source_ids"] == ["h1"]
    assert stored["known_at"] == "abc"
    assert stored["cache_hit"] is False
    repeat = mp.build_manifest(
        [row("nomem", True), row("nomem", True, prompt="p-nomem")], [ITEM], "m", ["nomem"]
    )
    assert repeat.rows[1]["trial_kind"] == "cache_hit_repeat"
    assert manifest.summary()["independent_trials"] == 1


def test_assemble_reports_budget_stops_and_not_estimable(tmp_path: Path) -> None:
    """正常 / 边界: 汇总给出配对读数、停机条件与三条反证; 基线全错时带坏率不可估计。"""
    prepared = {
        "n_tasks": 1,
        "tasks": [task()],
        "contrast": {"rules_vs_raw": 0},
        "visibility": {"counts": {"visible": 3, "future_commit": 0}},
        "memory": {"construction_ok": True},
    }
    payload = mp.assemble(
        [row("nomem", False, prompt="a"), row("raw", False, prompt="b")],
        prepared,
        ["nomem", "raw"],
        "model",
        exhausted=True,
        cap=5,
    )
    assert payload["official_score"] is None
    assert payload["budget"]["budget_exhausted"]
    assert "baseline_solves_nothing" in payload["triggered_stops"]
    assert payload["by_arm"]["raw"]["harm_rate"] == "不可估计"
    assert (
        payload["falsifications"]["dedupe_only_matches_rules"]["rules_vs_raw_visible_differs"] == 0
    )
    assert payload["ledger_per_stage"]["raw"]["retrieved"] == 2
    assert mp.code_digest() == mp.code_digest()


def test_assemble_declares_groups_matching_rows_and_audits_clean(tmp_path: Path) -> None:
    """正常 / 边界: 结果文件声明逐臂 groups 且与行重算一致; 没跑的臂不进 groups, 单列出来。"""
    prepared = {
        "n_tasks": 1,
        "tasks": [task()],
        "contrast": {"rules_vs_raw": 0},
        "visibility": {"counts": {"visible": 3, "future_commit": 0}},
        "memory": {"construction_ok": True},
    }
    complete = {"first_complete": True, "final_complete": True}
    truncated = {"first_complete": False, "final_complete": False}
    rows = [
        {**row("nomem", True, prompt="a"), **complete},
        {**row("raw", False, prompt="b"), **truncated},
        {**row("rules", True, prompt="c", fresh=0), **complete},
    ]
    payload = mp.assemble(
        rows, prepared, ["nomem", "raw", "rules", "verify_active"], "m", exhausted=True, cap=5
    )
    assert payload["groups"] == {
        "nomem": {
            "executions": 1,
            "first_json": 1,
            "final_json": 1,
            "applicable": 1,
            "passed": 1,
            "fresh_first_round": 1,
            "cache_hit_rows": 0,
            "unscorable": 0,
        },
        "raw": {
            "executions": 1,
            "first_json": 0,
            "final_json": 0,
            "applicable": 1,
            "passed": 0,
            "fresh_first_round": 1,
            "cache_hit_rows": 0,
            "unscorable": 0,
        },
        "rules": {
            "executions": 1,
            "first_json": 1,
            "final_json": 1,
            "applicable": 1,
            "passed": 1,
            "fresh_first_round": 0,
            "cache_hit_rows": 1,
            "unscorable": 0,
        },
    }
    assert payload["arms_not_run"] == ["verify_active"]
    assert audit(payload)["consistent"]
