"""差旅评测任务模板：数据集目录白名单与 argv 构造。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from dmsa.console.services.job_templates import build_argv, describe_templates
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError
from tests.console_support import build_store, make_settings


def _settings(tmp_path: Path, **overrides: object) -> ConsoleSettings:
    """构造带假 benchmarks 包与结果目录的设置。"""
    (tmp_path / "benchmarks").mkdir(parents=True, exist_ok=True)
    (tmp_path / "benchmarks" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "benchmarks" / "results").mkdir(parents=True, exist_ok=True)
    return make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path, **overrides)


def _travel_dataset(root: Path, name: str = "travel-pilot") -> Path:
    """造一个含 arcs.jsonl 的差旅数据集目录。"""
    dataset = root / name
    dataset.mkdir(parents=True, exist_ok=True)
    (dataset / "arcs.jsonl").write_text("", encoding="utf-8")
    return dataset


def test_template_is_exposed_without_dangerous_options() -> None:
    """差旅模板出现在清单里，且不暴露模型或密钥参数。"""
    templates = {item["key"]: item for item in describe_templates()}
    assert "vertical-travel" in templates
    serialized = json.dumps(templates["vertical-travel"])
    assert "--model" not in serialized
    assert "api-key" not in serialized
    assert "mem0" in templates["vertical-travel"]["options"]["arms"]["choices"]


def test_build_argv_runs_travel_kind(tmp_path: Path) -> None:
    """数据集在仓库内时，argv 指向差旅评测并带上选中的臂。"""
    settings = _settings(tmp_path)
    dataset = _travel_dataset(tmp_path / "data" / "travel")

    argv, normalized = build_argv(
        "vertical-travel", {"dataset": str(dataset), "arms": ["no_memory", "mem0"]}, settings
    )

    assert argv[:2] == ["-m", "benchmarks.vertical.multi_cli"]
    assert "--kind" in argv
    assert argv[argv.index("--kind") + 1] == "travel"
    assert argv[argv.index("--dataset") + 1] == "data/travel/travel-pilot"
    assert normalized["arms"] == ["no_memory", "mem0"]
    assert normalized["out"] == "benchmarks/results/console-vertical-travel.json"
    assert all(isinstance(part, str) for part in argv)


def test_build_argv_accepts_dataset_outside_repo_via_dataset_root(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """显式配置的数据集根目录里的差旅数据集可用，路径按绝对路径传参。"""
    outside = tmp_path_factory.mktemp("outside")
    dataset = _travel_dataset(outside)
    settings = _settings(tmp_path, dataset_roots=(outside,))

    argv, _ = build_argv("vertical-travel", {"dataset": str(dataset)}, settings)

    assert argv[argv.index("--dataset") + 1] == dataset.as_posix()


def test_build_argv_rejects_dataset_outside_allowed_roots(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """既不在仓库内、也不在配置的数据集根里的目录一律拒绝。"""
    outside = tmp_path_factory.mktemp("outside")
    dataset = _travel_dataset(outside)
    settings = _settings(tmp_path)

    with pytest.raises(ConsoleError, match="dataset"):
        build_argv("vertical-travel", {"dataset": str(dataset)}, settings)


def test_build_argv_requires_arcs_manifest(tmp_path: Path) -> None:
    """目录里没有 arcs.jsonl 时拒绝，避免跑一个空数据集。"""
    settings = _settings(tmp_path)
    dataset = tmp_path / "data" / "empty"
    dataset.mkdir(parents=True)

    with pytest.raises(ConsoleError, match=re.escape("arcs.jsonl")):
        build_argv("vertical-travel", {"dataset": str(dataset)}, settings)


def test_build_argv_rejects_missing_dataset(tmp_path: Path) -> None:
    """数据集是必填项，不能靠默认值蒙混过去。"""
    settings = _settings(tmp_path)

    with pytest.raises(ConsoleError, match="dataset"):
        build_argv("vertical-travel", {}, settings)


def test_build_argv_validates_travel_arms_and_ranges(tmp_path: Path) -> None:
    """非法臂与越界参数都被拒绝。"""
    settings = _settings(tmp_path)
    dataset = _travel_dataset(tmp_path / "data" / "travel")

    with pytest.raises(ConsoleError, match="arms"):
        build_argv(
            "vertical-travel", {"dataset": str(dataset), "arms": ["hybrid_evidence"]}, settings
        )
    with pytest.raises(ConsoleError, match="top_k"):
        build_argv("vertical-travel", {"dataset": str(dataset), "top_k": 0}, settings)
