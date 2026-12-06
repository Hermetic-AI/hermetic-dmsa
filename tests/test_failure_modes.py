"""失败模式分布：分类、聚合与 other 兜底。"""

import json

import pytest

from benchmarks.coding.failure_modes import (
    MODES,
    classify,
    classify_row,
    distribute,
    other_prefixes,
    rows_from_experiment,
    rows_from_result,
    run,
)
from dmsa.errors import DMSAError


def _row(arm="base", **extra):
    row = {
        "arm": arm,
        "initial_error": "",
        "final_error": "",
        "edit_status": "edited",
        "pass": False,
        "unscorable": False,
        "first_complete": True,
    }
    row.update(extra)
    return row


def test_every_measured_prefix_maps_to_its_own_mode():
    """正常路径：实测出现过的每个错误前缀都有专属模式。"""
    assert classify("incomplete JSON or malformed edit") == "malformed_json"
    assert classify("unknown file or invalid inclusive range") == "unknown_file_or_range"
    assert classify("range outside shown lines or invalid replacement in a.py: 1-2") == (
        "outside_shown_lines"
    )
    assert classify("Python syntax: invalid syntax at line 7 in a.py") == "python_syntax"
    assert classify("overlapping edits in a.py") == "overlapping_edits"
    assert classify("generation response lacks usage statistics after 3 attempts") == (
        "generation_payload"
    )


def test_empty_error_is_applied_and_unknown_prefix_is_other():
    """边界：空错误记 applied；没见过的字符串必须进 other 而不是被吞掉。"""
    assert classify("") == "applied"
    assert classify("   ") == "applied"
    assert classify("something nobody has seen") == "other"


def test_incomplete_generation_status_wins_over_the_error_text():
    """异常路径：整行生成失败时按基础设施缺陷归类，不看错误文案。"""
    assert classify("whatever", "incomplete_generation") == "generation_payload"


def test_classify_row_keeps_first_and_final_modes_apart():
    """正常路径：首轮与最终失败模式分别记录，应用与通过分开。"""
    item = classify_row(
        _row(
            initial_error="incomplete JSON or malformed edit",
            final_error="Python syntax: invalid syntax at line 7 in a.py",
            edit_status="edited",
            **{"pass": True},
        )
    )
    assert item["first_mode"] == "malformed_json"
    assert item["final_mode"] == "python_syntax"
    assert item["applied"] is True
    assert item["passed"] is True


def test_distribute_counts_and_rates_per_arm():
    """正常路径：按臂给计数与占比，占比分母是该臂行数。"""
    rows = [
        _row(arm="a", initial_error="Python syntax: x"),
        _row(arm="a", initial_error="Python syntax: y"),
        _row(arm="a"),
        _row(arm="b", initial_error="incomplete JSON or malformed edit"),
    ]
    out = distribute(rows)
    assert out["a"]["rows"] == 3
    assert out["a"]["first"] == {"python_syntax": 2, "applied": 1}
    assert out["a"]["first_rate"]["python_syntax"] == round(2 / 3, 4)
    assert out["b"]["first_rate"] == {"malformed_json": 1.0}
    assert out["a"]["applied"] == 3


def test_other_prefixes_are_reported_not_swallowed():
    """异常路径：落进 other 的原始前缀必须被列出来。"""
    rows = [
        _row(initial_error="mystery failure: details"),
        _row(final_error="another mystery"),
        _row(initial_error="Python syntax: x"),
    ]
    prefixes = other_prefixes(rows)
    assert prefixes == {"mystery failure": 1, "another mystery": 1}


def test_modes_cover_every_prefix_plus_applied_and_other():
    """边界：模式表必须包含全部前缀映射以及 applied / other。"""
    assert set(MODES) == {
        "malformed_json",
        "unknown_file_or_range",
        "outside_shown_lines",
        "python_syntax",
        "overlapping_edits",
        "generation_payload",
        "applied",
        "other",
    }


def test_rows_from_result_requires_a_rows_list(tmp_path):
    """异常路径：没有 rows 的结果文件必须报错。"""
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"groups": {}}), encoding="utf8")
    with pytest.raises(DMSAError):
        rows_from_result(path)


def test_rows_from_experiment_requires_receipts(tmp_path):
    """异常路径：实验目录没有 receipts 时必须报错。"""
    with pytest.raises(DMSAError):
        rows_from_experiment(tmp_path)


def test_run_writes_the_distribution_and_keeps_pass_as_secondary(tmp_path):
    """正常路径：写出分布文件，pass 只作为附属计数保留。"""
    rows = [_row(arm="a", **{"pass": True}), _row(arm="a", initial_error="Python syntax: x")]
    out = tmp_path / "fm.json"
    payload = run(out, rows, "unit-test")
    written = json.loads(out.read_text("utf8"))
    assert written["rows"] == 2
    assert written["by_arm"]["a"]["passed"] == 1
    assert "pass 在当前样本量下不可用" in written["caveats"]
    assert payload["modes"] == list(MODES)
