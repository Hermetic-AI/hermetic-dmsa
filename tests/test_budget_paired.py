"""预算配对模块的正常路径、异常路径与边界条件测试（不触网、不生成）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import budget_paired
from dmsa.errors import DMSAError


def _row(
    arm: str,
    *,
    project: str = "humanize",
    task: str = "ca892b368a535a79cc5e2181d052245b94fd6652",
    noise: str = "noisy",
    repeat: int = 0,
    evidence_budget: int = 256,
    first_limit: int = 256,
    evidence_mode: str = "keep",
    status: str = "ok",
    first_complete: bool = False,
    edit_status: str = "invalid_edit",
    initial_status: str = "invalid_edit",
    initial_error: str = "incomplete JSON or malformed edit",
    passed: bool = False,
    input_tokens: int = 1000,
    output_tokens: int = 256,
    evidence_digest: str = "digest",
    attempts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """构造一条与真实回执字段一致的行。"""
    return {
        "project": project,
        "task": task,
        "noise": noise,
        "split": "dev",
        "arm": arm,
        "repeat": repeat,
        "evidence_budget": evidence_budget,
        "first_limit": first_limit,
        "evidence_mode": evidence_mode,
        "flush": "deep",
        "model": "model",
        "evidence_digest": evidence_digest,
        "status": status,
        "first_complete": first_complete,
        "final_complete": first_complete,
        "initial_status": initial_status,
        "initial_error": initial_error,
        "edit_status": edit_status,
        "final_error": initial_error,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "judged": edit_status == "edited",
        "test_exit": 0 if passed else None,
        "unscorable": False,
        "old_exit": None,
        "pass": passed,
        "attempts": attempts
        if attempts is not None
        else [
            {
                "prompt_hash": "h",
                "prompt_tokens": 3000,
                "eval_count": first_limit,
                "done_reason": "length",
                "prompt_truncated": False,
                "evidence_tokens": evidence_budget,
                "evidence_truncated": True,
                "hunks": 2,
                "hunks_actionable": 0,
                "category": "undecidable_unparseable",
                "edits": [],
            }
        ],
        "test_log": "",
    }


def _write(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    """把行写成回执目录布局并返回实验目录。"""
    for row in rows:
        path = (
            tmp_path
            / "receipts"
            / f"{row['project']}-{row['task'][:7]}"
            / row["noise"]
            / f"{row['arm']}-r{row['repeat']}.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row, ensure_ascii=False), encoding="utf8")
    return tmp_path


def test_paired_rows_expose_deltas_and_totals(tmp_path: Path) -> None:
    """同一键下两臂的差值、汇总与变化列表都被如实算出。"""
    rows = [
        _row("base", input_tokens=1000),
        _row(
            "ev512",
            evidence_budget=512,
            input_tokens=1200,
            attempts=[
                {
                    "prompt_hash": "h2",
                    "prompt_tokens": 3200,
                    "eval_count": 256,
                    "done_reason": "length",
                    "prompt_truncated": False,
                    "evidence_tokens": 512,
                    "evidence_truncated": True,
                    "hunks": 2,
                    "hunks_actionable": 2,
                    "category": "used_file_only",
                    "edits": [],
                }
            ],
        ),
    ]
    payload = budget_paired.build(_write(tmp_path, rows), "base", ["ev512"])

    comparison = payload["comparisons"][0]
    assert comparison["paired_keys"] == 1
    assert comparison["unmatched"] == {"baseline_only": [], "arm_only": []}
    pair = comparison["pairs"][0]
    assert pair["delta"]["input_tokens"] == 200
    assert pair["delta"]["prompt_tokens_first"] == 200
    assert pair["delta"]["hunks_actionable_first"] == 2
    assert pair["evidence_digest_identical"] is True
    assert comparison["baseline_totals"]["hunks_actionable_rate"] == 0.0
    assert comparison["arm_totals"]["hunks_actionable_rate"] == 1.0
    assert comparison["arm_totals"]["token_per_attempt"] == 1200.0
    assert comparison["changed"]["first_complete"] == []


def test_unknown_arm_and_missing_baseline_raise(tmp_path: Path) -> None:
    """臂名没有回执、或基线臂缺失时抛出 DMSAError。"""
    rows = [_row("base")]
    experiment = _write(tmp_path, rows)

    with pytest.raises(DMSAError):
        budget_paired.build(experiment, "base", ["out512"])
    with pytest.raises(DMSAError):
        budget_paired.build(experiment, "out512", ["base"])
    with pytest.raises(DMSAError):
        budget_paired.load_rows(tmp_path / "missing")
    empty = tmp_path / "empty"
    (empty / "receipts").mkdir(parents=True)
    with pytest.raises(DMSAError):
        budget_paired.load_rows(empty)


def test_unmatched_keys_and_empty_attempts_are_kept(tmp_path: Path) -> None:
    """只在一侧出现的键记入 unmatched；残缺载荷行没有 attempt 时不崩溃。"""
    rows = [
        _row("base", repeat=0),
        _row("base", repeat=1),
        _row(
            "ev512",
            repeat=0,
            evidence_budget=512,
            status="incomplete_generation",
            first_complete=False,
            initial_status="incomplete_generation",
            initial_error="Ollama 返回残缺载荷",
            edit_status="incomplete_generation",
            input_tokens=0,
            output_tokens=0,
            attempts=[],
        ),
    ]
    comparison = budget_paired.build(_write(tmp_path, rows), "base", ["ev512"])["comparisons"][0]

    assert comparison["paired_keys"] == 1
    assert comparison["unmatched"]["baseline_only"] == [
        ["humanize", "ca892b368a535a79cc5e2181d052245b94fd6652", "noisy", 1]
    ]
    side = comparison["pairs"][0]["arm"]
    assert side["attempts"] == 0
    assert side["prompt_tokens_first"] is None
    assert side["token_per_attempt"] is None
    assert comparison["arm_totals"]["incomplete_generation"] == 1
    assert comparison["arm_totals"]["hunks_actionable_rate"] is None
    assert comparison["changed"]["edit_status"] == [
        ["humanize", "ca892b3", "noisy", 0]
    ]


def test_arms_without_shared_keys_raise(tmp_path: Path) -> None:
    """两臂存在但没有任何共同键时抛出 DMSAError，而不是给出空表。"""
    rows = [_row("base", repeat=0), _row("ev512", repeat=1)]
    with pytest.raises(DMSAError):
        budget_paired.build(_write(tmp_path, rows), "base", ["ev512"])


def test_legacy_rows_without_status_and_mode_are_not_inferred(tmp_path: Path) -> None:
    """旧格式回执缺 status / evidence_mode 时如实记缺失，不推断取值。"""
    base = _row("base")
    base.pop("status")
    base.pop("evidence_mode")
    rows = [base, _row("ev512_window", evidence_budget=512, evidence_mode="augment")]
    comparison = budget_paired.build(_write(tmp_path, rows), "base", ["ev512_window"])[
        "comparisons"
    ][0]

    assert comparison["pairs"][0]["baseline"]["status"] == "legacy_no_status"
    assert comparison["pairs"][0]["baseline"]["evidence_mode"] is None
    assert comparison["baseline_totals"]["status_missing"] == 1
    assert comparison["baseline_totals"]["evidence_mode_missing"] == 1
    assert comparison["baseline_totals"]["incomplete_generation"] == 0
    assert comparison["arm_totals"]["status_missing"] == 0
