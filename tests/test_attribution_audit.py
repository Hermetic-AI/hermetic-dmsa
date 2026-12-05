"""字段级归因审计脚本的正常、异常与边界行为."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.coding.attribution_audit import judge, main, probe_competitors, run_case
from benchmarks.coding.attribution_cases import CASES

_BY_ID = {case.id: case for case in CASES}


def test_two_files_two_tests_bind_correctly() -> None:
    """正常路径：两个文件各一处修改、两个具名测试各占一行时，两张卡都应绑定正确."""
    result = run_case(_BY_ID["ce1_two_files_two_tests"])
    assert result["n_cards"] == 2
    assert result["n_correct"] == 2
    assert result["binding_rate"] == 1.0
    assert result["missing_bindings"] == []
    assert {c["bound_patch"] for c in result["generated_cards"]} == {
        "TENANT_KEY_PATCH",
        "DARK_FLAG_PATCH",
    }


def test_unrelated_anonymous_pass_is_reported_as_wrong_binding() -> None:
    """异常路径：同一条消息里的无关匿名通过汇总仍会被绑成卡，必须判为错绑."""
    result = run_case(_BY_ID["ce9_unrelated_suite_same_message"])
    assert result["n_cards"] == 1
    assert result["n_correct"] == 0
    assert result["wrong_types"] == {"unrelated_anonymous_pass": 1}
    card = result["generated_cards"][0]
    assert card["verdict"] == "wrong"
    assert card["bound_patch"] == "TENANT_KEY_PATCH"
    assert any(f["field"] == "validation" for f in card["evidence_fields"])


def test_two_named_tests_on_one_line_produce_no_card() -> None:
    """边界：同一行两个具名测试时不应产生卡，缺失绑定必须如实列出."""
    result = run_case(_BY_ID["ce2_two_tests_one_line"])
    assert result["n_cards"] == 0
    assert result["binding_rate"] is None
    assert len(result["missing_bindings"]) == 2


def test_click_style_stem_mismatch_binds_to_the_only_pending_patch() -> None:
    """回归：测试按功能分文件、源码集中在 core.py 时，唯一待测修改必须绑定到验证它的测试."""
    result = run_case(_BY_ID["ce6_stem_mismatch_click_style"])
    assert result["n_cards"] == 1
    assert result["n_correct"] == 1
    assert result["missing_bindings"] == []
    assert result["generated_cards"][0]["bound_tests"] == [
        "tests/test_arguments.py::test_argument_help"
    ]


def test_same_patch_second_validation_is_dropped() -> None:
    """边界：同一补丁的第二个通过用例不会产生第二条字段级证据."""
    result = run_case(_BY_ID["ce10_two_tests_same_patch"])
    assert result["n_cards"] == 1
    assert result["missing_bindings"] == [
        "TENANT_KEY_PATCH::tests/test_cache.py::test_cross_tenant_leak"
    ]


def test_judge_marks_card_without_validation_as_wrong() -> None:
    """边界：没有验证字段的卡不能算正确绑定."""
    case = _BY_ID["ce1_two_files_two_tests"]
    verdict = judge(case, {"evidence_fields": [{"field": "patch", "text": "TENANT_KEY_PATCH"}]})
    assert verdict["verdict"] == "wrong"
    assert verdict["type"] == "no_test_bound"
    assert verdict["bound_tests"] == []


def test_competitors_are_reported_without_fabricated_numbers() -> None:
    """竞品只在依赖可导入时才算可用，否则必须带原因记为跳过."""
    rows = probe_competitors()
    assert {row["system"] for row in rows} == {"mem0", "zep", "letta"}
    for row in rows:
        if row["status"] == "skipped":
            assert row["reason"]


def test_main_writes_complete_result(tmp_path: Path, monkeypatch) -> None:
    """端到端：落盘结果必须含绑定率、错绑分布与每个反例的输入与证据区间."""
    output = tmp_path / "audit.json"
    monkeypatch.setattr("sys.argv", ["attribution_audit", "--output", str(output)])
    main()
    data = json.loads(output.read_text("utf8"))
    assert data["n_cases"] == len(CASES)
    assert data["n_generated_cards"] >= 1
    assert 0.0 <= data["binding_rate"] <= 1.0
    assert isinstance(data["wrong_type_distribution"], dict)
    assert "BPMA" in data["boundary"]
    for case in data["cases"]:
        assert case["input_messages"]
        assert "ground_truth" in case
        assert "generated_cards" in case
