"""pass 多数票：投票、噪声底与区间。"""

import json

import pytest

from benchmarks.coding.pass_vote import (
    group_by_repeat,
    group_by_variant,
    interval,
    load_rows,
    noise_floor,
    run,
    summarize,
    vote,
)
from dmsa.errors import DMSAError


def _row(arm, repeat=0, passed=False, project="p", task="abcdef1234", noise="noisy"):
    return {
        "arm": arm,
        "repeat": repeat,
        "project": project,
        "task": task,
        "noise": noise,
        "pass": passed,
    }


def test_vote_takes_the_strict_majority():
    """正常路径：严格多数时给出结论。"""
    assert vote([True, True, False])["majority"] is True
    assert vote([False, False, True])["majority"] is False
    assert vote([True, True, False])["unanimous"] is False
    assert vote([True, True])["unanimous"] is True


def test_vote_abstains_on_a_tie():
    """边界：平票必须弃权，不能随便挑一个。"""
    result = vote([True, False])
    assert result["majority"] is None
    assert result["unanimous"] is False
    assert result["yes"] == 1
    assert result["no"] == 1


def test_vote_rejects_an_empty_list():
    """异常路径：空票池必须报错。"""
    with pytest.raises(DMSAError):
        vote([])


def test_group_by_repeat_keeps_one_treatment_per_key():
    """正常路径：repeat 模式按臂分组，组内是同一处理的多次重复。"""
    rows = [_row("base", 0, True), _row("base", 1, False), _row("out512", 0, True)]
    groups = group_by_repeat(rows)
    assert set(groups) == {("p", "abcdef1", "noisy", "base"), ("p", "abcdef1", "noisy", "out512")}
    assert len(groups[("p", "abcdef1", "noisy", "base")]) == 2


def test_group_by_variant_needs_two_declared_arms():
    """异常路径：变体集合不足两个臂时必须报错，避免把单一处理当成投票。"""
    with pytest.raises(DMSAError):
        group_by_variant([_row("base")], ["base"])


def test_group_by_variant_drops_keys_with_a_single_variant():
    """边界：某个键只出现一个变体时没有可投票的对照，必须丢掉。"""
    rows = [_row("base"), _row("base_nl_strip"), _row("other", project="q", task="zzzzzzz")]
    groups = group_by_variant(rows, ["base", "base_nl_strip"])
    assert list(groups) == [("p", "abcdef1", "noisy")]
    assert len(groups[("p", "abcdef1", "noisy")]) == 2


def test_summarize_marks_a_deterministic_vote_as_uninformative():
    """正常路径：所有组一致时必须如实标记投票没有信息量。"""
    groups = {
        ("p", "t1", "noisy", "base"): [_row("base", 0, True), _row("base", 1, True)],
        ("p", "t2", "noisy", "base"): [_row("base", 0, False), _row("base", 1, False)],
    }
    summary = summarize(groups, 0.1667)
    assert summary["groups"] == 2
    assert summary["split_groups"] == 0
    assert summary["vote_informative"] is False
    assert summary["majority_passed"] == 1


def test_summarize_reports_split_groups_and_ties():
    """正常路径：有分歧时投票才有信息量，平票单独计数。"""
    groups = {
        ("p", "t1", "noisy"): [_row("base", 0, True), _row("base_nl_strip", 0, False)],
        ("p", "t2", "noisy"): [_row("base", 0, True), _row("base_nl_strip", 0, True)],
    }
    summary = summarize(groups, 0.1667)
    assert summary["split_groups"] == 1
    assert summary["ties"] == 1
    assert summary["vote_informative"] is True
    assert summary["majority_passed"] == 1


def test_interval_uses_the_noise_floor_as_row_instability():
    """正常路径：区间半宽由噪声底翻转率与行数决定。"""
    result = interval(0.25, 16, 0.1667)
    assert result["rate"] == 0.25
    assert result["half_width"] > 0
    assert result["lower"] < 0.25 < result["upper"]
    assert interval(0.25, 16, 0.0)["half_width"] == 0.0


def test_interval_rejects_zero_rows():
    """异常路径：没有行时不得给出区间。"""
    with pytest.raises(DMSAError):
        interval(0.0, 0, 0.1667)


def test_noise_floor_reads_the_measured_flip_rate(tmp_path):
    """正常路径：翻转率来自实测对照文件。"""
    path = tmp_path / "floor.json"
    path.write_text(
        json.dumps(
            {
                "comparisons": [
                    {"paired_keys": 16, "pass_changed": [1, 2, 3, 4]},
                    {"paired_keys": 16, "pass_changed": []},
                ]
            }
        ),
        encoding="utf8",
    )
    floor = noise_floor(path)
    assert floor["paired_keys"] == 32
    assert floor["pass_changed"] == 4
    assert floor["flip_rate"] == 4 / 32


def test_noise_floor_rejects_a_file_without_pairs(tmp_path):
    """异常路径：没有配对键时不得编造翻转率。"""
    path = tmp_path / "floor.json"
    path.write_text(json.dumps({"comparisons": []}), encoding="utf8")
    with pytest.raises(DMSAError):
        noise_floor(path)


def test_load_rows_requires_receipts(tmp_path):
    """异常路径：实验目录没有 receipts 时必须报错。"""
    with pytest.raises(DMSAError):
        load_rows(tmp_path)


def test_run_writes_the_mode_and_the_caveat(tmp_path):
    """正常路径：结果文件写明模式、声明的臂与确定性告警。"""
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    for index, passed in enumerate((True, False)):
        (receipts / f"base-r{index}.json").write_text(
            json.dumps(_row("base", index, passed)), encoding="utf8"
        )
    floor = tmp_path / "floor.json"
    floor.write_text(
        json.dumps({"comparisons": [{"paired_keys": 16, "pass_changed": [1, 2]}]}), encoding="utf8"
    )
    out = tmp_path / "vote.json"
    payload = run(out, tmp_path, "repeat", [], floor)
    written = json.loads(out.read_text("utf8"))
    assert written["mode"] == "repeat"
    assert written["summary"]["vote_informative"] is True
    assert "重复生成在当前协议下是确定的" in written["caveats"]
    assert payload["noise_floor"]["flip_rate"] == 2 / 16


def test_run_rejects_an_unknown_mode(tmp_path):
    """异常路径：未知模式必须报错。"""
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    floor = tmp_path / "floor.json"
    floor.write_text(
        json.dumps({"comparisons": [{"paired_keys": 1, "pass_changed": []}]}), encoding="utf8"
    )
    with pytest.raises(DMSAError):
        run(tmp_path / "out.json", tmp_path, "bogus", [], floor)
