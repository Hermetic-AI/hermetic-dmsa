"""错误绑定反例回归测试（方案 §4.1: 验证证据的字段级绑定口径）.

反例来自 benchmarks.coding.attribution_cases 的人工标注集, 通过真实写入链路
（CodingMemory + verdicts 抽取）复跑并按 ground truth 裁决. 修复口径:
匿名套件汇总与同包异模块的包范围回退都是弱绑定, 需要与补丁路径或当前任务
描述词元相关才给强验证; 多测试单行的场景无法消歧时留待确认, 不为覆盖率
把每个测试挂到每个补丁.
"""

from __future__ import annotations

from benchmarks.coding.attribution_audit import run_case
from benchmarks.coding.attribution_cases import CACHE_BUG, CASES
from benchmarks.coding.attribution_extra_cases import EXTRA_CASES
from dmsa.memory.adapters.verification import SUITE_AGGREGATE, _scope_related

ALL_CASES = (*CASES, *EXTRA_CASES)


def run(case_id: str) -> dict[str, object]:
    """按 ID 找到反例并跑审计."""
    for case in ALL_CASES:
        if case.id == case_id:
            return run_case(case)
    raise AssertionError(f"unknown case: {case_id}")


def test_unrelated_suite_summary_is_not_strong_verification() -> None:
    """ce9: 同消息里无关套件的匿名通过汇总不得产生已验证卡（方案 §4.1）."""
    row = run("ce9_unrelated_suite_same_message")
    assert row["wrong_types"] == {}
    assert row["missing_bindings"] == []


def test_packaged_unrelated_named_test_is_not_bound() -> None:
    """x2: 包内模块遇到同包外无关具名测试时不再绑定（方案 §4.1）."""
    row = run("x2_packaged_unrelated_test")
    assert row["wrong_types"] == {}
    assert row["missing_bindings"] == []


def test_cross_file_click_style_match_is_protected() -> None:
    """ce6: 包范围回退的正确跨文件匹配不被弱绑定门槛误伤."""
    row = run("ce6_stem_mismatch_click_style")
    assert row["n_correct"] == 1
    assert row["wrong_types"] == {}
    assert row["missing_bindings"] == []


def test_named_multi_test_and_split_adds_stay_correct() -> None:
    """ce1/ce8/ce10: 具名多测试场景的全部绑定仍正确、无误绑."""
    for case_id in (
        "ce1_two_files_two_tests",
        "ce8_patch_and_test_split_adds",
        "ce10_two_tests_same_patch",
    ):
        row = run(case_id)
        assert row["wrong_types"] == {}, case_id
        assert row["n_correct"] >= 1, case_id


def test_same_patch_second_validation_is_attached_not_dropped() -> None:
    """ce10 多对多（方案 §4.1）: 同一补丁的第二条具名验证并入开卡, 逐对可核对."""
    row = run("ce10_two_tests_same_patch")
    assert row["missing_bindings"] == []
    validations = [
        f
        for card in row["generated_cards"]
        for f in card["evidence_fields"]
        if f["field"] == "validation"
    ]
    assert len(validations) == 2


def test_same_file_unrelated_case_is_not_attached_for_coverage() -> None:
    """ce3: 同文件的无关用例（ttl 之于租户补丁）不得为覆盖率挂到补丁上."""
    row = run("ce3_same_file_unrelated_test")
    assert row["wrong_types"] == {}
    assert row["missing_bindings"] == []
    validations = [
        f
        for card in row["generated_cards"]
        for f in card["evidence_fields"]
        if f["field"] == "validation"
    ]
    assert len(validations) == 1


def test_same_line_two_named_tests_bind_pairwise_without_cross_binding() -> None:
    """ce2 多对多（方案 §4.1）: 同一行两个具名测试逐对绑定, 不跨补丁误挂."""
    row = run("ce2_two_tests_one_line")
    assert row["wrong_types"] == {}
    assert row["missing_bindings"] == []
    assert row["n_correct"] == 2
    bound = {
        (card["bound_patch"], test)
        for card in row["generated_cards"]
        for test in (card.get("bound_tests") or [])
    }
    assert ("TENANT_KEY_PATCH", "tests/test_cache.py::test_tenant_isolation") in bound
    assert ("DARK_FLAG_PATCH", "tests/test_theme.py::test_dark_flag") in bound
    # 不为覆盖率把测试挂到另一个补丁
    assert ("TENANT_KEY_PATCH", "tests/test_theme.py::test_dark_flag") not in bound
    assert ("DARK_FLAG_PATCH", "tests/test_cache.py::test_tenant_isolation") not in bound


def test_genuinely_ambiguous_cases_stay_unbound() -> None:
    """x3/ce5/ce7: 真歧义（双待测匿名/包内歧义）、预测句仍不产生绑定."""
    for case_id in (
        "x3_packaged_two_pending_ambiguous",
        "ce5_unnamed_pass_two_pending",
        "ce7_prediction_only",
    ):
        row = run(case_id)
        assert row["wrong_types"] == {}, case_id
        assert row["n_cards"] == 0, case_id


def test_scope_related_prefix_semantics() -> None:
    """单元: 词元相关性允许 test_ 前缀剥离与前缀包含 (arguments↔argument)."""
    line = "tests/test_arguments.py::test_argument_help PASSED"
    assert _scope_related(line, "src/click/core.py", "src/click/core.py 的 argument 帮助记录丢失。")
    assert not _scope_related(
        "tests/test_theme.py::test_dark_flag PASSED",
        "src/pkg/cache.py",
        "src/pkg/cache.py 返回了别的租户的旧值。",
    )
    assert not _scope_related("theme suite: 4 passed in 0.20s", "src/cache.py", CACHE_BUG)


def test_suite_aggregate_pattern_recognition() -> None:
    """单元: 套件汇总行被识别出作用域词元, 普通通过行不受影响."""
    assert SUITE_AGGREGATE.search("theme suite: 4 passed in 0.20s")
    assert SUITE_AGGREGATE.search("cache_suite: 3 passed")
    assert not SUITE_AGGREGATE.search("tests/test_cache.py::test_tenant PASSED")
    assert not SUITE_AGGREGATE.search("4 passed in 0.20s")
