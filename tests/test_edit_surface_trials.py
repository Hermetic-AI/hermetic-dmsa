"""edit_surface_trials 的配对索引、预检拒跑与断点续跑测试。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import edit_surface_trials
from benchmarks.coding.edit_surface_trials import _pair_rows, run
from benchmarks.coding.public_replay import digest
from dmsa.errors import DMSAError

PLAN_ITEM = {
    "project": "p",
    "task": "t1",
    "noise": "n1",
    "split": "factorial",
    "factorial": True,
    "previous_points": [],
}


def _baseline(path: Path) -> Path:
    rows = [
        {
            "project": "p",
            "task": "t1",
            "noise": "n1",
            "pass": False,
            "edit_status": "edited",
            "model": "m",
        },
    ]
    path.write_text(json.dumps({"rows": rows}), "utf8")
    return path


def _plan_ready(monkeypatch, model: str = "m") -> None:
    """把冻结计划与历史指纹换成最小可跑替身，保留真实指纹校验。"""
    frozen = [PLAN_ITEM]
    fingerprint = digest(
        [model, frozen, edit_surface_trials.POLICIES, sorted(edit_surface_trials.FACTORIAL)]
    )
    monkeypatch.setattr(
        edit_surface_trials,
        "load",
        lambda path: {"model": model, "plan_sha256": fingerprint},
    )
    monkeypatch.setattr(edit_surface_trials, "build_plan", lambda labs, history_model: frozen)
    monkeypatch.setattr(edit_surface_trials, "version", lambda: model)
    monkeypatch.setattr(edit_surface_trials, "codec", lambda: object())
    monkeypatch.setattr(edit_surface_trials, "flush", lambda tag, mode: None)


def test_pair_rows_indexes_by_project_task_noise(tmp_path: Path) -> None:
    """正常路径：基线行按 (project, task, noise) 唯一索引。"""
    rows = _pair_rows(_baseline(tmp_path / "base.json"))
    assert rows[("p", "t1", "n1")]["pass"] is False


def test_pair_rows_rejects_an_empty_baseline(tmp_path: Path) -> None:
    """异常路径：空基线无法配对，直接拒绝。"""
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"rows": []}), "utf8")
    with pytest.raises(DMSAError):
        _pair_rows(path)


def test_run_rejects_an_unknown_arm(tmp_path: Path, monkeypatch) -> None:
    """异常路径：未知臂名在消耗任何生成之前拒跑。"""
    _plan_ready(monkeypatch)
    with pytest.raises(DMSAError) as excinfo:
        run(
            "run",
            [tmp_path],
            tmp_path,
            tmp_path / "out.json",
            ["bogus"],
            _baseline(tmp_path / "base.json"),
        )
    assert "unknown edit-surface arms" in str(excinfo.value)


def test_run_rejects_a_baseline_from_another_model(tmp_path: Path, monkeypatch) -> None:
    """异常路径：配对基线模型指纹与当前模型不一致时拒跑，防止跨模型配对。"""
    _plan_ready(monkeypatch, model="m")
    monkeypatch.setattr(edit_surface_trials, "version", lambda: "other")

    def fail_execute(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("must not execute")

    monkeypatch.setattr(edit_surface_trials, "_execute", fail_execute)
    with pytest.raises(DMSAError) as excinfo:
        run(
            "run",
            [tmp_path],
            tmp_path,
            tmp_path / "out.json",
            ["sr"],
            _baseline(tmp_path / "base.json"),
        )
    assert "another model" in str(excinfo.value)


def test_run_pairs_rows_and_resumes_without_rework(tmp_path: Path, monkeypatch) -> None:
    """正常路径：逐行落盘、记基线配对字段，二次运行跳过已完成行。"""
    _plan_ready(monkeypatch, model="m")
    calls: list[tuple[str, str]] = []

    def fake_execute(item: dict[str, Any], labs: list[Path], *rest: Any) -> dict[str, Any]:
        arm = rest[3]
        calls.append((item["task"], arm))
        return {
            "project": "p",
            "task": item["task"],
            "noise": item["noise"],
            "arm": arm,
            "pass": True,
        }

    monkeypatch.setattr(edit_surface_trials, "_execute", fake_execute)
    output = tmp_path / "out.json"
    run("run", [tmp_path], tmp_path, output, ["sr"], _baseline(tmp_path / "base.json"))
    rows = json.loads(output.read_text("utf8"))["rows"]
    assert rows[0]["baseline_pass"] is False
    assert rows[0]["delta"] == 1
    run("run", [tmp_path], tmp_path, output, ["sr"], _baseline(tmp_path / "base.json"))
    assert calls == [("t1", "sr")]
