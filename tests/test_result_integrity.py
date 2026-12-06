"""结果文件完整性：审计、别名补行与溯源字段。"""

import json
import sys

import pytest

from benchmarks.coding.result_integrity import (
    alias_rows,
    audit,
    derived_stats,
    factorial_keys,
    main,
    provenance,
    repair,
)
from dmsa.errors import DMSAError


def _row(arm: str, project: str, task: str, noise: str, **extra):
    row = {
        "arm": arm,
        "repo": project,
        "task": task,
        "noise": noise,
        "first_complete": True,
        "final_complete": True,
        "edit_status": "edited",
        "pass": False,
        "visible_changed": 0,
        "source_changed": 0,
    }
    row.update(extra)
    return row


def _data(**override):
    plan = [
        {"project": "p", "task": "t1", "noise": "relevant", "factorial": True},
        {"project": "p", "task": "t1", "noise": "noisy", "factorial": True},
        {"project": "p", "task": "t2", "noise": "relevant", "factorial": False},
    ]
    rows = [
        _row("fixed", "p", "t1", "relevant", first_complete=False, edit_status="invalid_edit"),
        _row("fixed", "p", "t1", "noisy"),
        _row("fixed", "p", "t2", "relevant"),
    ]
    groups = {
        "fixed": {
            "executions": 3,
            "first_json": 2,
            "final_json": 3,
            "applicable": 2,
            "passed": 0,
            "visible_changed": 0,
            "source_changed": 0,
        },
        "first256": {
            "executions": 2,
            "first_json": 1,
            "final_json": 2,
            "applicable": 1,
            "passed": 0,
            "visible_changed": 0,
            "source_changed": 0,
        },
    }
    data = {"plan": plan, "rows": rows, "groups": groups}
    data.update(override)
    return data


def test_audit_reports_the_missing_arm_rows():
    """正常路径：groups 声明了 rows 里没有的臂时必须点名。"""
    report = audit(_data())
    assert report["rows"] == 3
    assert report["group_executions_total"] == 5
    assert report["arms_declared_without_rows"] == ["first256"]
    assert report["consistent"] is False
    assert report["per_arm"]["fixed"]["mismatches"] == {}


def test_audit_is_consistent_when_every_arm_has_rows():
    """边界：每个臂都有行且重算一致时 consistent 为真。"""
    data = _data()
    data["rows"] = data["rows"] + [
        _row("first256", "p", "t1", "relevant", first_complete=False, edit_status="invalid_edit"),
        _row("first256", "p", "t1", "noisy"),
    ]
    report = audit(data)
    assert report["consistent"] is True
    assert report["arms_declared_without_rows"] == []
    assert report["group_executions_total"] == report["rows"]


def test_repair_adds_verifiable_alias_rows():
    """正常路径：补出的别名行必须逐字等于源臂对应行，只改 arm。"""
    data = _data()
    out = repair(data)
    added = [r for r in out["rows"] if r["arm"] == "first256"]
    assert len(added) == 2
    source = [r for r in data["rows"] if r["arm"] == "fixed"][:2]
    for new, old in zip(added, source, strict=True):
        assert {k: v for k, v in new.items() if k != "arm"} == {
            k: v for k, v in old.items() if k != "arm"
        }
    assert out["arm_aliases"]["first256"]["source_arm"] == "fixed"
    assert audit(out)["consistent"] is True


def test_repair_refuses_when_alias_already_has_rows():
    """异常路径：别名臂已经有行时不得重复补。"""
    data = _data()
    data["rows"] = data["rows"] + [_row("first256", "p", "t1", "relevant")]
    with pytest.raises(DMSAError):
        repair(data)


def test_repair_refuses_when_alias_is_not_declared():
    """异常路径：groups 里没有声明的臂不得凭空造出来。"""
    data = _data()
    data["groups"].pop("first256")
    with pytest.raises(DMSAError):
        repair(data)


def test_repair_refuses_when_source_lacks_rows_for_the_keys():
    """异常路径：源臂缺行时不得用别的行顶替。"""
    data = _data()
    data["rows"] = [r for r in data["rows"] if r["task"] != "t1"]
    with pytest.raises(DMSAError):
        repair(data)


def test_repair_refuses_when_derived_stats_contradict_the_declaration():
    """异常路径：补出的行重算结果与 groups 声明不一致时必须拒绝写入。"""
    data = _data()
    data["groups"]["first256"]["passed"] = 1
    with pytest.raises(DMSAError):
        repair(data)


def test_alias_rows_refuses_a_key_count_mismatch():
    """边界：源臂在同一键上有多行时按行数拒绝，避免歧义。"""
    data = _data()
    data["rows"] = data["rows"] + [_row("fixed", "p", "t1", "relevant")]
    with pytest.raises(DMSAError):
        alias_rows(data, "first256", "fixed", factorial_keys(data))


def test_derived_stats_only_counts_what_rows_carry():
    """边界：行里没有的字段不会被猜出来。"""
    stats = derived_stats([{"arm": "a", "first_complete": True}])
    assert stats["executions"] == 1
    assert stats["first_json"] == 1
    assert stats["applicable"] == 0
    assert stats["passed"] == 0


def test_provenance_reads_the_digest_from_the_source_results(tmp_path):
    """正常路径：模型指纹来自 source_results，flush 没有记录时写 null 并说明。"""
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"model": "abc123"}), encoding="utf8")
    block = provenance({"flush": None}, source)
    assert block["model_digest"] == "abc123"
    assert block["model_digest_source"] == str(source)
    assert block["flush"] is None
    assert "无法从落盘数据判定" in block["flush_note"]


def test_provenance_without_source_file_is_honest(tmp_path):
    """异常路径：源文件不存在时不得编造指纹。"""
    block = provenance({}, tmp_path / "missing.json")
    assert block["model_digest"] is None
    assert block["model_digest_source"] is None


def test_provenance_keeps_a_recorded_flush():
    """边界：源结果已经记录 flush 时原样沿用。"""
    block = provenance({"flush": "deep"}, None)
    assert block["flush"] == "deep"
    assert "沿用" in block["flush_note"]


def test_provenance_for_a_file_that_never_runs_a_model():
    """边界：纯解析 / 纯 SQL 的诊断文件不得借用别人的模型指纹。"""
    block = provenance({"flush": "deep"}, None, ran_model=False)
    assert block["model_digest"] is None
    assert block["model_digest_source"] is None
    assert block["flush"] is None
    assert "不运行模型" in block["flush_note"]


def test_cli_writes_repaired_data_and_a_separate_report(tmp_path, monkeypatch):
    """正常路径：命令行补行后写回数据文件，并把前后审计写进单独的报告文件。"""
    target = tmp_path / "frozen.json"
    target.write_text(json.dumps(_data()), encoding="utf8")
    out = tmp_path / "out.json"
    report = tmp_path / "report.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "result_integrity",
            str(target),
            "--repair-alias",
            "first256",
            "--output",
            str(out),
            "--report",
            str(report),
        ],
    )
    main()
    data = json.loads(out.read_text("utf8"))
    written = json.loads(report.read_text("utf8"))
    assert audit(data)["consistent"] is True
    assert written["audit_before"]["consistent"] is False
    assert written["audit_after"]["consistent"] is True
    assert written["written"] == str(out)


def test_cli_writes_top_level_model_digest_and_flush(tmp_path, monkeypatch):
    """正常路径：溯源既写顶层 model_digest / flush，也写带说明的 provenance 块。"""
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"model": "digest-abc"}), encoding="utf8")
    target = tmp_path / "diag.json"
    target.write_text(json.dumps({"rows": [], "groups": {}}), encoding="utf8")
    out = tmp_path / "diag-out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "result_integrity",
            str(target),
            "--add-provenance",
            str(source),
            "--output",
            str(out),
        ],
    )
    main()
    data = json.loads(out.read_text("utf8"))
    assert data["model_digest"] == "digest-abc"
    assert data["flush"] is None
    assert data["provenance"]["model_digest_source"] == str(source)
    assert "无法从落盘数据判定" in data["provenance"]["flush_note"]


def test_cli_marks_a_file_that_never_ran_a_model(tmp_path, monkeypatch):
    """边界：不运行模型的文件必须写 null，而不是借用源文件的指纹。"""
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"model": "digest-abc"}), encoding="utf8")
    target = tmp_path / "diag.json"
    target.write_text(json.dumps({"rows": [], "groups": {}}), encoding="utf8")
    out = tmp_path / "diag-out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "result_integrity",
            str(target),
            "--add-provenance",
            str(source),
            "--no-model",
            "--output",
            str(out),
        ],
    )
    main()
    data = json.loads(out.read_text("utf8"))
    assert data["model_digest"] is None
    assert data["flush"] is None
    assert "不运行模型" in data["provenance"]["flush_note"]
