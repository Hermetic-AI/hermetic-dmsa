"""四子项逐题净增模块的正常路径、异常路径与边界条件测试（只用合成小数据）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import slice_net_gain, slice_net_gain_pairing
from dmsa.errors import DMSAError

KIND_MAP = {
    ("humanize", "ca892b3"): "bug",
    ("marshmallow", "5761bea"): "bug",
    ("boltons", "673e010"): "feature",
}

REAL_RESULT = (
    Path(__file__).resolve().parents[1] / "benchmarks" / "results" / "budget-ablation-1206.json"
)


def _row(
    arm: str,
    *,
    project: str = "humanize",
    task: str = "ca892b368a535a79cc5e2181d052245b94fd6652",
    noise: str = "relevant",
    repeat: int = 0,
    passed: bool = False,
    first_complete: bool = False,
    edit_status: str = "invalid_edit",
) -> dict[str, Any]:
    """构造一条最小回执行（字段与消融回执一致）。"""
    return {
        "project": project,
        "task": task,
        "noise": noise,
        "repeat": repeat,
        "arm": arm,
        "pass": passed,
        "first_complete": first_complete,
        "edit_status": edit_status,
        "model": "test-model",
    }


def _result(tmp_path: Path, rows: list[dict[str, Any]], name: str = "run.json") -> Path:
    """把行包成结果文件写到临时目录。"""
    path = tmp_path / name
    path.write_text(json.dumps({"rows": rows}), encoding="utf8")
    return path


def test_build_reports_per_question_net_gain_and_slice_totals(tmp_path: Path) -> None:
    """逐题救回/带坏/无变化与每子项小计、n 都按配对差如实算出。"""
    rows = [
        _row("base", passed=False),
        _row("ev512", passed=True),
        _row(
            "base",
            project="marshmallow",
            task="5761bea1c5b31b237a96db7ce9d6c78f4089eb15",
            passed=True,
        ),
        _row(
            "ev512",
            project="marshmallow",
            task="5761bea1c5b31b237a96db7ce9d6c78f4089eb15",
            passed=False,
        ),
        _row(
            "base",
            project="boltons",
            task="673e010d0afabc2f530e8d1f67f0a47c37afa7f4",
            passed=False,
        ),
        _row(
            "ev512",
            project="boltons",
            task="673e010d0afabc2f530e8d1f67f0a47c37afa7f4",
            passed=False,
        ),
    ]
    path = _result(tmp_path, rows)
    payload = slice_net_gain.build([(path, "base", "ev512")], KIND_MAP)

    assert payload["official_score"] is None
    assert payload["diagnostics"]["status"] == "net_gain_computed"
    assert payload["inputs"][0]["rows"] == 6
    contrast = payload["contrasts"][0]
    assert contrast["paired_keys"] == 3
    bug = contrast["slices"]["bug/relevant"]
    assert bug["n_questions"] == 2
    assert bug["n_pairs"] == 2
    assert bug["metrics"]["pass"] == {
        "rescued": 1,
        "harmed": 1,
        "unchanged": 0,
        "net_pairs": 0,
        "improved": 1,
        "worsened": 1,
        "unchanged_questions": 0,
        "net_questions": 0,
    }
    verdicts = {q["project"]: q["verdict"] for q in bug["questions"]}
    assert verdicts == {"humanize": "improved", "marshmallow": "worsened"}
    feature = contrast["slices"]["feature/relevant"]
    assert feature["n_questions"] == 1
    assert feature["metrics"]["pass"]["net_pairs"] == 0
    assert feature["questions"][0]["verdict"] == "unchanged"
    assert contrast["slices"]["bug/noisy"]["n_questions"] == 0
    assert contrast["totals"]["pass"]["net_questions"] == 0


def test_missing_file_bad_json_and_bad_rows_raise(tmp_path: Path) -> None:
    """文件缺失、JSON 损坏、回执缺字段与空清单都抛出 DMSAError。"""
    with pytest.raises(DMSAError):
        slice_net_gain.load_rows(tmp_path / "absent.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf8")
    with pytest.raises(DMSAError):
        slice_net_gain.load_rows(broken)
    empty = _result(tmp_path, [], name="empty.json")
    with pytest.raises(DMSAError):
        slice_net_gain.load_rows(empty)
    bad_row = _row("base")
    bad_row.pop("edit_status")
    path = _result(tmp_path, [bad_row], name="bad-row.json")
    with pytest.raises(DMSAError):
        slice_net_gain.build([(path, "base", "ev512")], KIND_MAP)
    with pytest.raises(DMSAError):
        slice_net_gain.build([], KIND_MAP)


def test_missing_arm_and_no_shared_keys_yield_diagnostic_only(tmp_path: Path) -> None:
    """臂缺失或无共同配对键时不硬造数字，只留下缺口诊断。"""
    rows = [_row("base"), _row("ev512", repeat=1)]
    path = _result(tmp_path, rows)
    payload = slice_net_gain.build([(path, "base", "nope"), (path, "base", "ev512")], KIND_MAP)

    assert payload["contrasts"] == []
    assert payload["diagnostics"]["status"] == "diagnostic_only"
    reasons = [entry["reason"] for entry in payload["diagnostics"]["unavailable_contrasts"]]
    assert any("missing arms" in reason for reason in reasons)
    assert "no paired keys between the two arms" in reasons
    assert payload["diagnostics"]["data_gaps"] == list(slice_net_gain.DATA_GAPS)


def test_unmapped_kind_rows_are_reported_not_guessed(tmp_path: Path) -> None:
    """kind 映射不到的题进诊断清单，不猜归属、不进任何子项。"""
    rows = [
        _row("base"),
        _row("ev512", passed=True),
        _row("base", project="unknownlib", task="deadbee0000000000000000000000000000000001"),
        _row(
            "ev512",
            project="unknownlib",
            task="deadbee0000000000000000000000000000000001",
            passed=True,
        ),
    ]
    payload = slice_net_gain.build([(_result(tmp_path, rows), "base", "ev512")], KIND_MAP)

    contrast = payload["contrasts"][0]
    assert contrast["paired_keys"] == 2
    assert sum(s["n_pairs"] for s in contrast["slices"].values()) == 1
    unmapped = payload["diagnostics"]["unmapped_kind_keys"]
    assert [(item["project"], item["noise"]) for item in unmapped] == [
        ("unknownlib", "relevant")
    ]
    assert contrast["totals"]["pass"]["net_pairs"] == 1


def test_mixed_repeats_net_to_zero_but_keep_per_repeat_detail(tmp_path: Path) -> None:
    """同题两个重复一救一带坏时题级净为 0，逐重复明细保留两种结果。"""
    rows = [
        _row("base", repeat=0, passed=False),
        _row("ev512", repeat=0, passed=True),
        _row("base", repeat=1, passed=True),
        _row("ev512", repeat=1, passed=False),
    ]
    payload = slice_net_gain.build([(_result(tmp_path, rows), "base", "ev512")], KIND_MAP)

    question = payload["contrasts"][0]["slices"]["bug/relevant"]["questions"][0]
    assert question["verdict"] == "unchanged"
    assert question["metrics"]["pass"]["net"] == 0
    assert [r["pass"] for r in question["repeats"]] == ["rescued", "harmed"]
    totals = payload["contrasts"][0]["slices"]["bug/relevant"]["metrics"]["pass"]
    assert (totals["rescued"], totals["harmed"], totals["net_pairs"]) == (1, 1, 0)


def test_corpus_kind_map_resolves_factorial_tasks() -> None:
    """语料映射覆盖消融回执的四道题，取值只有 bug / feature。"""
    mapping = slice_net_gain.corpus_kind_map()

    assert mapping[("humanize", "ca892b3")] == "bug"
    assert mapping[("marshmallow", "5761bea")] == "bug"
    assert mapping[("boltons", "673e010")] == "feature"
    assert mapping[("tenacity", "815c34f")] == "feature"
    assert set(mapping.values()) == {"bug", "feature"}


def test_parse_pair_rejects_malformed_specs() -> None:
    """PATH=BASE->ARM 之外的声明格式直接报错。"""
    for spec in ("noseparator", "path=onlybase", "=base->arm", "path=base->"):
        with pytest.raises(DMSAError):
            slice_net_gain._parse_pair(spec)
    path, baseline, arm = slice_net_gain._parse_pair("some/run.json=base->ev512")
    assert (path.as_posix(), baseline, arm) == ("some/run.json", "base", "ev512")


def test_metric_helpers_cover_applicable_and_labels() -> None:
    """applicable 由 edit_status 推出，delta / 净值标签按三档折算。"""
    row = _row("base", first_complete=True, edit_status="edited")

    assert slice_net_gain_pairing.metric_value(row, "pass") == 0
    assert slice_net_gain_pairing.metric_value(row, "first_complete") == 1
    assert slice_net_gain_pairing.metric_value(row, "applicable") == 1
    assert slice_net_gain_pairing.outcome_label(1) == "rescued"
    assert slice_net_gain_pairing.outcome_label(-1) == "harmed"
    assert slice_net_gain_pairing.outcome_label(0) == "unchanged"
    assert slice_net_gain_pairing.verdict_label(2) == "improved"
    assert slice_net_gain_pairing.verdict_label(-1) == "worsened"
    assert slice_net_gain_pairing.verdict_label(0) == "unchanged"


@pytest.mark.skipif(not REAL_RESULT.is_file(), reason="冻结结果文件不可用")
def test_frozen_budget_ablation_recomputes_expected_net_gain() -> None:
    """对真实回执重算时，四子项净增与 12-08 报表口径一致（只读冻结文件）。"""
    rows = slice_net_gain.load_rows(REAL_RESULT)
    block = slice_net_gain_pairing.pair_contrast(
        rows, "base", "ev512", slice_net_gain.corpus_kind_map()
    )

    assert block["paired_keys"] == 16
    for name in ("bug/relevant", "bug/noisy"):
        pass_metrics = block["slices"][name]["metrics"]["pass"]
        assert (pass_metrics["rescued"], pass_metrics["harmed"]) == (0, 2)
        assert pass_metrics["net_pairs"] == -2
        assert pass_metrics["net_questions"] == -1
    for name in ("feature/relevant", "feature/noisy"):
        assert block["slices"][name]["metrics"]["pass"]["net_pairs"] == 0
    harmed = {
        (q["project"], q["task_prefix"])
        for name in block["slices"].values()
        for q in name["questions"]
        if q["verdict"] == "worsened"
    }
    assert harmed == {("humanize", "ca892b3")}
