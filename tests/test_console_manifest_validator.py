"""清单 v1 校验器：与 benchmarks 实现的一致性与错误信息精度。"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.services import manifest_validator
from dmsa.errors import ConsoleError
from tests.test_console_manifests import manifest_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]


def _mutations() -> list[tuple[str, Any]]:
    """返回一组应当被拒绝的清单变体。"""

    def schema(raw: dict[str, Any]) -> None:
        raw["schema_version"] = 2

    def empty_tasks(raw: dict[str, Any]) -> None:
        raw["tasks"] = []

    def three_levels(raw: dict[str, Any]) -> None:
        raw["noise_counts"] = {"low": 1, "medium_low": 3, "high": 10}

    def negative_level(raw: dict[str, Any]) -> None:
        raw["noise_counts"] = {"low": -1, "medium_low": 3, "medium_high": 6, "high": 10}

    def bad_kind(raw: dict[str, Any]) -> None:
        raw["tasks"][0]["kind"] = "chore"

    def duplicate_ids(raw: dict[str, Any]) -> None:
        raw["tasks"].append(copy.deepcopy(raw["tasks"][0]))

    def distractors_not_list(raw: dict[str, Any]) -> None:
        raw["tasks"][0]["distractors"] = {"kind": "irrelevant", "text": "x"}

    def too_few_distractors(raw: dict[str, Any]) -> None:
        raw["tasks"][0]["distractors"] = raw["tasks"][0]["distractors"][:2]

    def blank_query(raw: dict[str, Any]) -> None:
        raw["tasks"][0]["query"] = "   "

    def distractor_without_text(raw: dict[str, Any]) -> None:
        raw["tasks"][0]["distractors"][0] = {"kind": "irrelevant"}

    return [
        ("schema", schema),
        ("empty_tasks", empty_tasks),
        ("three_levels", three_levels),
        ("negative_level", negative_level),
        ("bad_kind", bad_kind),
        ("duplicate_ids", duplicate_ids),
        ("distractors_not_list", distractors_not_list),
        ("too_few_distractors", too_few_distractors),
        ("blank_query", blank_query),
        ("distractor_without_text", distractor_without_text),
    ]


def test_validator_agrees_with_benchmarks_on_real_fixture(tmp_path: Path) -> None:
    """与 benchmarks 的清单校验在真实夹具与一组变体上结论一致。"""
    dataset = pytest.importorskip("benchmarks.coding.dataset")
    fixture = REPO_ROOT / "benchmarks" / "coding" / "fixtures" / "mini.json"
    raw = json.loads(fixture.read_text(encoding="utf-8"))

    assert manifest_validator.validate_manifest(raw) == dataset.load_manifest(fixture)
    for name, mutate in _mutations():
        broken = copy.deepcopy(raw)
        mutate(broken)
        target = tmp_path / f"{name}.json"
        target.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(ValueError, match=r"."):
            dataset.load_manifest(target)
        with pytest.raises(ConsoleError):
            manifest_validator.validate_manifest(broken)


def test_validator_reports_precise_messages() -> None:
    """校验错误指出具体字段位置。"""
    manifest = manifest_fixture()
    manifest["tasks"][0]["distractors"] = []

    with pytest.raises(ConsoleError) as excinfo:
        manifest_validator.validate_manifest(manifest)

    assert "tasks[0].distractors" in excinfo.value.message


def test_validator_accepts_default_noise_counts() -> None:
    """缺省 noise_counts 时与基准实现一样按默认档位校验。"""
    manifest = manifest_fixture()
    del manifest["noise_counts"]

    assert manifest_validator.validate_manifest(manifest)["tasks"]


def test_manifest_slug_rejects_traversal() -> None:
    """清单 ID 不允许路径穿越。"""
    for candidate in ("../evil", "a/b", "..", "", "x" * 80):
        with pytest.raises(ConsoleError):
            manifest_validator.manifest_slug(candidate)
    assert manifest_validator.manifest_slug("fixture-1") == "fixture-1"
