"""跨系统归因审计竞品侧的测试（goal 提示词 P1-B）.

验收: 没跑的系统指标是 None 而不是 0; 未授权时拒绝联网安装; 包名不写死在代码里;
本系统数字与 attribution_audit 同口径。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from benchmarks.coding.attribution_competitors import (
    AUDIT_VENV,
    COMPETITORS,
    CompetitorEnvError,
    binding_row,
    cross_report,
    ensure_env,
    install_commands,
    probe,
)


def test_probe_reports_skipped_with_specific_reasons(tmp_path: Path) -> None:
    """正常路径: 没装包、没有审计环境时全部 skipped, 原因逐条写明。"""
    rows = probe(tmp_path / "projects", tmp_path)
    assert [row["system"] for row in rows] == [name for name, _ in COMPETITORS]
    assert all(row["status"] == "skipped" for row in rows)
    assert all("D5 未授权" in row["reason"] for row in rows)
    assert all(row["binding_rate"] is None and row["coverage"] is None for row in rows)
    assert "本机也没有源码克隆" in rows[-1]["reason"]


def test_probe_uses_local_clone_to_narrow_the_reason(tmp_path: Path) -> None:
    """边界条件: 有源码克隆但没装包 —— 原因里不再说「没有克隆」。"""
    projects = tmp_path / "projects"
    (projects / "mem0").mkdir(parents=True)
    first = probe(projects, tmp_path)[0]
    assert "本机也没有源码克隆" not in first["reason"]
    assert "包不可导入" in first["reason"]


def test_binding_row_never_invents_numbers() -> None:
    """边界条件: 「能跑」也不等于「测到了」—— 未经实测的指标都是 None。"""
    runnable = binding_row("x", True)
    assert runnable == {
        "system": "x",
        "status": "ran",
        "reason": "",
        "binding_rate": None,
        "coverage": None,
    }
    assert binding_row("y", False, "why")["status"] == "skipped"


def test_install_commands_build_venv_then_pip(tmp_path: Path) -> None:
    """正常路径: 先建虚拟环境再装给定规格; 包名来自调用方。"""
    venv = tmp_path / AUDIT_VENV
    commands = install_commands(venv, ["pkg-a==1", "pkg-b"])
    assert commands[0][:4] == [sys.executable, "-m", "venv", str(venv)]
    assert commands[1][1:] == ["-m", "pip", "install", "pkg-a==1", "pkg-b"]
    assert commands[1][0].endswith("python.exe" if sys.platform == "win32" else "python")


def test_install_requires_non_empty_specs(tmp_path: Path) -> None:
    """异常路径: 没给规格或有空白规格时拒绝。"""
    with pytest.raises(CompetitorEnvError, match="non-empty pip spec"):
        install_commands(tmp_path / AUDIT_VENV, [])
    with pytest.raises(CompetitorEnvError, match="non-empty pip spec"):
        install_commands(tmp_path / AUDIT_VENV, ["  "])


def test_ensure_env_refuses_without_authorisation(tmp_path: Path) -> None:
    """异常 / 正常: 未授权直接拒绝（不发起任何安装）; 授权后返回待执行命令。"""
    with pytest.raises(CompetitorEnvError, match="D5 未授权"):
        ensure_env(tmp_path / AUDIT_VENV, ["pkg"], allow_install=False)
    assert not (tmp_path / AUDIT_VENV).exists()
    commands = ensure_env(tmp_path / AUDIT_VENV, ["pkg"], allow_install=True)
    assert len(commands) == 2


def test_cross_report_separates_our_numbers_from_skipped(tmp_path: Path) -> None:
    """正常路径: 本系统的两项指标分开报, 竞品为 None; official_score 恒为 null。"""
    report = cross_report(tmp_path / "projects", tmp_path, extra=False)
    ours, competitors = report["systems"][0], report["systems"][1:]
    assert ours["status"] == "ran"
    assert ours["binding_rate"] is not None
    assert ours["coverage"] is not None
    assert ours["n_cases"] == len(report["cases"])
    assert report["n_ran"] == 1
    assert report["official_score"] is None
    assert all(row["status"] == "skipped" for row in competitors)
