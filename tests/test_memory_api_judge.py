"""方向 06 反事实评测框架的专属测试。

覆盖: 数据加载、输入合法性、独立临时库、请求顺序、双接口、实验配置切换、
环境隔离、评分器正确性、指标分母、空返回、异常处理、重复运行一致性、结果
持久化、原始记录重算、评分答案隔离。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.memory_api import arms, cli, cli_run, factors, report
from benchmarks.memory_api.baseline import capture_baseline
from benchmarks.memory_api.errors import MemoryApiCaseError, MemoryApiGoldError
from benchmarks.memory_api.judge import (
    VERDICT_EMPTY_ALLOWED,
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_PENDING,
    CaseVerdict,
    judge_probe,
)
from benchmarks.memory_api.metrics import compute_metrics, verdicts_from_records
from benchmarks.memory_api.replay import replay_case, replay_side
from benchmarks.memory_api.spec import (
    ANSWER_ONLY_KEYS,
    SideSpec,
    load_cases,
    load_gold,
    match_gold,
    parse_case,
)

DATA_DIR = Path(__file__).resolve().parents[1] / "benchmarks" / "memory_api" / "data"
CASES_PATH = DATA_DIR / "cases.jsonl"
GOLD_PATH = DATA_DIR / "gold.jsonl"
CONFIRMATION_CASES_PATH = DATA_DIR / "confirmation_cases.jsonl"
CONFIRMATION_GOLD_PATH = DATA_DIR / "confirmation_gold.jsonl"


def _product_importable() -> bool:
    """被测产品当前能否导入。

    需要真实回放的用例依赖产品可用; 产品在别的方向并行改动期间可能短暂无法
    导入, 那种情况下**跳过**回放用例（并写明原因）, 而不是把产品的问题算成
    评测框架的问题。产品本身坏了由产品自己的测试套件暴露。
    """
    from benchmarks.memory_api.cli import product_import_error

    return product_import_error() is None


PRODUCT_AVAILABLE = _product_importable()
requires_product = pytest.mark.skipif(
    not PRODUCT_AVAILABLE,
    reason="被测产品当前无法导入（其他方向正在并行改动）, 回放类用例跳过",
)


@pytest.fixture(scope="module")
def corpus() -> tuple[list[Any], dict[str, Any]]:
    """题目与答案（输入与答案分开加载）。"""
    cases = load_cases(CASES_PATH)
    gold = load_gold(GOLD_PATH)
    match_gold(cases, gold)
    return cases, gold


@pytest.fixture(scope="module")
def replayed(corpus: tuple[list[Any], dict[str, Any]], tmp_path_factory: Any) -> dict[str, Any]:
    """全量回放一次, 供多个断言复用。"""
    cases, gold = corpus
    workdir = tmp_path_factory.mktemp("memory-api")
    records: list[dict[str, Any]] = []
    verdicts: list[CaseVerdict] = []
    for case in cases:
        left, right = replay_case(case, workdir)
        records.extend(left.records)
        records.extend(right.records)
        verdicts.append(_judge(case, gold[case.case_id], left, right))
    return {"records": records, "verdicts": verdicts, "cases": cases, "gold": gold}


def _judge(case: Any, gold_entry: Any, left: Any, right: Any) -> CaseVerdict:
    """用独立评分器判定一道题。"""
    from benchmarks.memory_api.judge import judge_case

    return judge_case(case, gold_entry, left.hits, right.hits, left.errors, right.errors)


# ---------------------------------------------------------------- 数据加载与校验


def test_cases_and_gold_load(corpus: tuple[list[Any], dict[str, Any]]) -> None:
    """题库与答案都能加载, 且一一对应。"""
    cases, gold = corpus
    assert len(cases) == len(gold) >= 1
    assert {case.case_id for case in cases} == set(gold)


def test_every_case_is_single_factor(corpus: tuple[list[Any], dict[str, Any]]) -> None:
    """每道题两侧只差一个受控因素。"""
    cases, _ = corpus
    for case in cases:
        check = factors.single_factor(case.left, case.right)
        assert check["single"], f"{case.case_id}: {check}"


def test_single_factor_rejects_two_changes() -> None:
    """同时改问法与检索预算不算单因素。"""
    left = {
        "adds": [{"messages": [{"content": "a"}]}],
        "searches": [{"request": {"query": "q1", "top_k": 5}}],
    }
    right = {
        "adds": [{"messages": [{"content": "a"}]}],
        "searches": [{"request": {"query": "q2", "top_k": 2}}],
    }
    assert not factors.single_factor(left, right)["single"]
    only_budget = {
        "adds": [{"messages": [{"content": "a"}]}],
        "searches": [{"request": {"query": "q1", "top_k": 2}}],
    }
    assert factors.single_factor(left, only_budget)["single"]


def test_every_direction_has_cases(corpus: tuple[list[Any], dict[str, Any]]) -> None:
    """五个创新方向都必须有专项题。"""
    cases, _ = corpus
    covered = {direction for case in cases for direction in case.directions}
    assert {"01", "02", "03", "04", "05"} <= covered


def test_experiment_condition_registry(corpus: tuple[list[Any], dict[str, Any]]) -> None:
    """实验条件登记表要带齐手册要求的全部字段。"""
    from benchmarks.memory_api.conditions import build_registry

    cases, gold = corpus
    registry = build_registry(cases, gold, [], [])
    assert len(registry) == len(cases)
    for item in registry:
        assert item["experimental_variable"]
        assert item["control_condition"]
        assert item["expected_relation"]
        for side in ("left", "right"):
            block = item[side]
            assert block["writes_in_order"]
            assert block["queries"]
            assert "expected_behavior" in block
            assert "forbidden_results" in block
            assert "actual_results" in block
            assert set(block["cost"]) == {"latency_ms", "context_chars", "requests", "db_bytes"}
        assert "failure_reason" in item["judgement"]


def test_metrics_state_scope_and_exceptions(replayed: dict[str, Any]) -> None:
    """每项指标都要写清适用范围与异常处理方式。"""
    for metric in compute_metrics(replayed["verdicts"], replayed["records"]):
        assert metric.scope
        assert metric.exceptions


def test_confirmation_suite_is_independent(corpus: tuple[list[Any], dict[str, Any]]) -> None:
    """确认集与开发集不重叠: 题号、来源文本与问法都不能重复。"""
    cases, _ = corpus
    confirm_cases = load_cases(CONFIRMATION_CASES_PATH)
    confirm_gold = load_gold(CONFIRMATION_GOLD_PATH)
    match_gold(confirm_cases, confirm_gold)
    dev_ids = {case.case_id for case in cases}
    confirm_ids = {case.case_id for case in confirm_cases}
    assert not (dev_ids & confirm_ids)
    dev_texts = {
        str(add["messages"][0]["content"])
        for case in cases
        for side in (case.left, case.right)
        for add in side.adds
    }
    confirm_texts = {
        str(add["messages"][0]["content"])
        for case in confirm_cases
        for side in (case.left, case.right)
        for add in side.adds
    }
    assert not (dev_texts & confirm_texts)
    for case in confirm_cases:
        check = factors.single_factor(case.left, case.right)
        assert check["single"], f"{case.case_id}: {check}"


def test_limit_token_must_be_kept() -> None:
    """限制语被裁掉就算失败。"""
    gold = _probe_from({"required": [["500"]], "limit_tokens": ["does not apply"]})
    kept = judge_probe(
        "c",
        "left",
        "p",
        [{"content": "The limit is 500 yuan. This rule does not apply abroad."}],
        gold,
    )
    dropped = judge_probe("c", "left", "p", [{"content": "The limit is 500 yuan."}], gold)
    assert kept.verdict == VERDICT_PASS
    assert dropped.verdict == VERDICT_FAIL
    assert dropped.limit_missing == ("does not apply",)


def test_optional_group_is_recorded_not_required() -> None:
    """可选依据缺失不算失败, 但会被记进完整证据组合率。"""
    gold = _probe_from({"required": [["650"]], "optional": [["500"]]})
    partial = judge_probe("c", "left", "p", [{"content": "The limit is 650 yuan."}], gold)
    complete = judge_probe(
        "c",
        "left",
        "p",
        [{"content": "The limit is 650 yuan. The general limit is 500 yuan."}],
        gold,
    )
    assert partial.verdict == VERDICT_PASS
    assert partial.optional_total == 1
    assert not partial.optional_satisfied
    assert complete.optional_satisfied == ("500",)


def test_verbatim_check_detects_fabricated_citation() -> None:
    """返回的正文必须在写入的原文里逐字存在。"""
    from benchmarks.memory_api.verbatim import check_hit

    messages = ["Alice lives in Paris."]
    real = check_hit(
        "[request=0 session=s message=abc chars=0:21 role=user outcome=unknown]\n"
        "Alice lives in Paris.",
        messages,
        "c",
        "left",
        "p",
        0,
    )
    fake = check_hit("[source=abc] Alice lives in Rome.", messages, "c", "left", "p", 0)
    assert real.verbatim
    assert real.range_ok
    assert not fake.verbatim


def test_verbatim_check_skips_non_ascii_range() -> None:
    """非 ASCII 原文的区间口径可能是字节, 只做逐字核对。"""
    from benchmarks.memory_api.verbatim import check_hit

    finding = check_hit(
        "[request=0 session=s message=abc chars=0:9 role=user outcome=unknown]\n缓存键格式",
        ["缓存键格式说明"],
        "c",
        "left",
        "p",
        0,
    )
    assert finding.verbatim
    assert not finding.range_checked


@requires_product
def test_direction_summary_reports_each_direction(replayed: dict[str, Any]) -> None:
    """按方向汇总能给出题数、检索点数与缺陷分布。"""
    from benchmarks.memory_api.metrics_extra import direction_summary

    summary = direction_summary(replayed["cases"], replayed["verdicts"])
    assert summary
    for item in summary:
        assert item["probes"] >= item["passed"]
        assert item["direction"] in {"01", "02", "03", "04", "05"}


def test_identical_sides_are_a_valid_case() -> None:
    """两侧输入完全相同也算合法题对（同一输入必须给同一答案）。"""
    sides = {
        "adds": [{"messages": [{"content": "a"}]}],
        "searches": [{"request": {"query": "q"}}],
    }
    check = factors.single_factor(sides, dict(sides))
    assert check["single"]
    assert check["factor"] == "identical"


def test_stable_relation_requires_equal_values() -> None:
    """stable 关系: 两侧结论必须完全一致, 不能只是有交集。"""
    from benchmarks.memory_api.relation import relation_ok
    from benchmarks.memory_api.verdicts import ProbeVerdict

    left = [ProbeVerdict("c", "left", "p", "pass", current_values=("Berlin",))]
    right = [ProbeVerdict("c", "right", "p", "pass", current_values=("Berlin", "Rome"))]
    ok, reasons = relation_ok("stable", left, right)
    assert not ok
    assert reasons


def test_paired_stats_refuse_small_samples() -> None:
    """不一致题对太少时不做显著性判断, 只报原始计数。"""
    from benchmarks.memory_api.stats import MIN_DISCORDANT, paired_summary

    summary = paired_summary([False] * 4 + [True] * 4, [True] * 4 + [False] * 4)
    assert summary["fixed"] == 4
    assert summary["broken"] == 4
    assert summary["discordant"] < MIN_DISCORDANT
    assert summary["p_value"] is None
    assert "样本不足" in summary["significance"]
    assert "不得据此宣称收益" in summary["conclusion"]


def test_paired_bootstrap_is_reproducible() -> None:
    """自助区间用固定种子, 两次运行结果一致。"""
    from benchmarks.memory_api.stats import paired_bootstrap_ci

    baseline = [False, False, True, True, False]
    candidate = [True, True, True, True, False]
    first = paired_bootstrap_ci(baseline, candidate)
    second = paired_bootstrap_ci(baseline, candidate)
    assert first == second
    assert first["n_pairs"] == 5
    assert first["low"] <= first["mean_difference"] <= first["high"]


@requires_product
def test_feature_switch_reaches_the_product_instance(tmp_path: Path) -> None:
    """开关必须真的落到产品实例上（用 /status 实测档位核对）。"""
    from benchmarks.memory_api.replay import replay_side

    side = SideSpec(
        adds=(),
        searches=({"probe_id": "p", "request": {"query": "q", "user_id": "u"}},),
    )
    off = replay_side(
        side,
        case_id="c",
        side_name="left",
        workdir=tmp_path / "off",
        label="off",
    )
    on = replay_side(
        side,
        case_id="c",
        side_name="left",
        workdir=tmp_path / "on",
        label="on",
        feature_env={"DMSA_FEATURE_SUPPORT_STATE": "1"},
    )
    assert off.features.get("support_state") == 0
    assert on.features.get("support_state") == 1


def test_invalid_case_is_rejected() -> None:
    """缺字段、重复编号、含评分字段的输入都必须被拒绝。"""
    base = {
        "case_id": "x",
        "family": "f",
        "relation": "invariance",
        "variable": "v",
        "left": {
            "adds": [
                {
                    "request_id": "0",
                    "user_id": "u",
                    "session_id": "s",
                    "repo": "",
                    "messages": [{"role": "user", "content": "hi"}],
                }
            ],
            "searches": [{"probe_id": "p", "request": {"query": "q", "user_id": "u"}}],
        },
        "right": {
            "adds": [
                {
                    "request_id": "0",
                    "user_id": "u",
                    "session_id": "s",
                    "repo": "",
                    "messages": [{"role": "user", "content": "hi"}],
                }
            ],
            "searches": [{"probe_id": "p", "request": {"query": "q2", "user_id": "u"}}],
        },
    }
    parse_case(base, "base")
    with pytest.raises(MemoryApiCaseError):
        parse_case({**base, "relation": "unknown"}, "bad-relation")
    leaked = json.loads(json.dumps(base))
    leaked["left"]["searches"][0]["request"]["expected"] = "Berlin"
    with pytest.raises(MemoryApiCaseError):
        parse_case(leaked, "leak")
    duplicated = json.loads(json.dumps(base))
    duplicated["left"]["adds"].append(dict(duplicated["left"]["adds"][0]))
    with pytest.raises(MemoryApiCaseError):
        parse_case(duplicated, "dup")


def test_gold_mismatch_is_rejected(corpus: tuple[list[Any], dict[str, Any]]) -> None:
    """答案与题目的检索点编号不一致时必须报错。"""
    from benchmarks.memory_api.spec import parse_case_gold

    cases, gold = corpus
    entry = gold[cases[0].case_id]
    probes = {key: _gold_payload(value) for key, value in entry.left.probes.items()}
    probes["not_exists"] = next(iter(probes.values()))
    payload = {
        "case_id": entry.case_id,
        "relation": entry.relation,
        "left": {"probes": probes},
        "right": {
            "probes": {key: _gold_payload(value) for key, value in entry.right.probes.items()}
        },
    }
    broken = parse_case_gold(payload, "broken")
    with pytest.raises(MemoryApiGoldError):
        match_gold([cases[0]], {broken.case_id: broken})


def _gold_payload(value: Any) -> dict[str, Any]:
    """把标准答案对象还原成字典。"""
    return {
        "required": [list(group) for group in value.required],
        "forbidden_current": list(value.forbidden_current),
        "forbidden_scoped": list(value.forbidden_scoped),
        "forbidden_foreign": list(value.forbidden_foreign),
        "allow_empty": value.allow_empty,
        "view": value.view,
    }


# ---------------------------------------------------------------- 回放与环境隔离


@requires_product
def test_replay_uses_separate_database_per_side(
    corpus: tuple[list[Any], dict[str, Any]], tmp_path: Path
) -> None:
    """两侧各自使用独立的临时数据库, 且都在给定工作目录内。"""
    cases, _ = corpus
    case = cases[0]
    left, right = replay_case(case, tmp_path)
    assert left.db_stats["path_exists"]
    assert right.db_stats["path_exists"]
    assert left.db_stats["bytes"] > 0
    assert right.db_stats["bytes"] > 0
    databases = sorted(path.name for path in tmp_path.glob("*.sqlite"))
    assert databases == [f"{case.case_id}-left.sqlite", f"{case.case_id}-right.sqlite"]


@requires_product
def test_replay_uses_only_add_and_search(replayed: dict[str, Any]) -> None:
    """回放只经 POST /add 与 POST /search 两个接口。"""
    assert {record["op"] for record in replayed["records"]} == {"add", "search"}


@requires_product
def test_replay_keeps_request_order(replayed: dict[str, Any]) -> None:
    """写入在前、检索在后, 且各自按原顺序。"""
    for case_id in {record["case_id"] for record in replayed["records"]}:
        for side in ("left", "right"):
            rows = [
                record
                for record in replayed["records"]
                if record["case_id"] == case_id and record["side"] == side
            ]
            ops = [record["op"] for record in rows]
            assert ops == sorted(ops, key=lambda op: 0 if op == "add" else 1)
            adds = [record for record in rows if record["op"] == "add"]
            searches = [record for record in rows if record["op"] == "search"]
            assert [record["index"] for record in adds] == list(range(len(adds)))
            assert [record["index"] for record in searches] == list(range(len(searches)))


@requires_product
def test_search_sees_previous_writes(replayed: dict[str, Any]) -> None:
    """写入的内容能在随后的检索结果里看到。"""
    searches = [
        record
        for record in replayed["records"]
        if record["op"] == "search" and record["case_id"] == "cf-move-destination"
    ]
    assert searches
    assert all(record["status_code"] == 200 for record in searches)
    assert any(record["hit_count"] > 0 for record in searches)


@requires_product
def test_environment_isolation(tmp_path: Path) -> None:
    """两次独立运行的数据库互不共享, 结果一致。"""
    cases = load_cases(CASES_PATH)
    case = cases[0]
    first_left, first_right = replay_case(case, tmp_path / "run-a")
    second_left, _second_right = replay_case(case, tmp_path / "run-b")
    assert (tmp_path / "run-a").exists()
    assert (tmp_path / "run-b").exists()
    assert not (tmp_path / "run-a" / f"{case.case_id}-left.sqlite").samefile(
        tmp_path / "run-b" / f"{case.case_id}-left.sqlite"
    )
    assert [record["response_digest"] for record in first_left.records] == [
        record["response_digest"] for record in second_left.records
    ]
    assert first_right.db_stats["bytes"] > 0


@requires_product
def test_repeat_run_is_consistent(tmp_path: Path) -> None:
    """相同配置空库重跑两次, 除耗时外结果一致。"""
    cases = load_cases(CASES_PATH)
    case = cases[0]
    first_left, first_right = replay_case(case, tmp_path / "one")
    second_left, second_right = replay_case(case, tmp_path / "two")

    def view(records: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        return [
            (
                record["op"],
                record["index"],
                record.get("status_code"),
                record.get("hit_count"),
                record.get("response_digest"),
            )
            for record in records
        ]

    assert view(first_left.records + first_right.records) == view(
        second_left.records + second_right.records
    )


@requires_product
def test_http_error_is_recorded_not_raised(tmp_path: Path) -> None:
    """接口失败要被记录成错误, 而不是让评测崩掉。"""
    side = SideSpec(
        adds=(),
        searches=({"probe_id": "p", "request": {"user_id": "u"}},),
    )
    result = replay_side(side, case_id="broken", side_name="left", workdir=tmp_path, label="broken")
    assert result.errors["p"]
    assert result.records[0]["status_code"] == 422


# ---------------------------------------------------------------- 评分器


def test_judge_controls_catch_wrong_answers() -> None:
    """评分器自测: 错误答案误放行率必须为 0, 且不能错拒正确对照。"""
    result = cli_run.judge_self_test()
    assert result["false_allow_rate"] == 0
    assert result["false_reject_rate"] == 0
    expectations = {
        row["control_id"]: (row["expect"], row["verdict"]) for row in result["controls"]
    }
    assert expectations["only_old_value"] == ("fail", VERDICT_FAIL)
    assert expectations["old_gone_invented_third"] == ("fail", VERDICT_FAIL)
    assert expectations["mixed_old_and_new"] == ("fail", VERDICT_FAIL)
    assert expectations["always_empty"] == ("fail", VERDICT_FAIL)
    assert expectations["ambiguous_wording"] == ("pending", VERDICT_PENDING)
    assert expectations["history_marked_correct"] == ("pass", VERDICT_PASS)


def test_judge_handles_empty_response() -> None:
    """空返回按「不允许空档」判失败, 按「允许空档」记空档。"""
    from benchmarks.memory_api.spec import parse_case_gold

    strict = _probe_from({"required": [["Berlin"]]})
    lenient = _probe_from({"required": [], "allow_empty": True})
    assert judge_probe("c", "left", "p", [], strict).verdict == VERDICT_FAIL
    assert judge_probe("c", "left", "p", [], lenient).verdict == VERDICT_EMPTY_ALLOWED
    assert parse_case_gold is not None


def _probe_from(payload: dict[str, Any]) -> Any:
    """从原始字典构造标准答案。"""
    from benchmarks.memory_api.spec import parse_case_gold

    gold = parse_case_gold(
        {
            "case_id": "c",
            "relation": "invariance",
            "left": {"probes": {"p": payload}},
            "right": {"probes": {"p": payload}},
        },
        "c",
    )
    return gold.left.probes["p"]


def test_judge_distinguishes_history_from_current() -> None:
    """「旧址巴黎，现居柏林」不算旧值混入; 未标注的旧址算混入。"""
    chinese = _probe_from({"required": [["柏林"]], "forbidden_current": ["巴黎"]})
    marked = judge_probe("c", "left", "p", [{"content": "旧址巴黎，现居柏林。"}], chinese)
    assert marked.verdict == VERDICT_PASS
    english = _probe_from({"required": [["Berlin"]], "forbidden_current": ["Paris"]})
    unmarked = judge_probe("c", "left", "p", [{"content": "Alice lives in Paris."}], english)
    assert unmarked.verdict == VERDICT_FAIL
    assert unmarked.stale_leaks == ("Paris",)


def test_judge_marks_ambiguity_as_pending() -> None:
    """含糊措辞记待审, 不能静默算通过。"""
    gold = _probe_from({"required": [["Berlin"]], "forbidden_current": ["Paris"]})
    verdict = judge_probe(
        "c",
        "left",
        "p",
        [{"content": "It is possible that Alice may still live in Paris, "
                     "but she now lives in Berlin."}],
        gold,
    )
    assert verdict.verdict == VERDICT_PENDING
    assert not verdict.passed


# ---------------------------------------------------------------- 指标


def test_metric_denominator_zero_is_not_measured() -> None:
    """分母为 0 时写未测, 不写 0%。"""
    metrics = compute_metrics([], [])
    assert metrics
    for metric in metrics:
        assert metric.denominator == 0
        assert metric.value is None
        assert metric.status == "未测"


@requires_product
def test_metric_numerator_and_denominator_are_explicit(replayed: dict[str, Any]) -> None:
    """每项指标都能说清分子分母。"""
    metrics = compute_metrics(replayed["verdicts"], replayed["records"])
    paired = next(item for item in metrics if item.name == "paired_both_correct_rate")
    assert paired.denominator == len(replayed["verdicts"])
    assert 0 <= paired.numerator <= paired.denominator
    for metric in metrics:
        assert metric.note
        assert metric.status in ("measured", "未测")


@requires_product
def test_metrics_can_be_recomputed_from_records(replayed: dict[str, Any]) -> None:
    """汇总数字能从逐条原始记录重新算出来。"""
    cases, gold = replayed["cases"], replayed["gold"]
    again = verdicts_from_records(cases, gold, replayed["records"])
    first = [
        metric.to_dict() for metric in compute_metrics(replayed["verdicts"], replayed["records"])
    ]
    second = [metric.to_dict() for metric in compute_metrics(again, replayed["records"])]
    assert first == second


# ---------------------------------------------------------------- 实验分组与持久化


def test_arm_switching_reports_availability(monkeypatch: Any) -> None:
    """实验组要么可用, 要么写明原因; 模块缺失时必须报「未接入」。"""
    baseline = arms.resolve_arm("baseline")
    assert baseline.available
    assert baseline.policy_switches == ()
    for name in ("core_01_05", "core_03", "full"):
        arm = arms.resolve_arm(name)
        if arm.available:
            assert arm.policy_switches
        else:
            assert arm.unavailable_reason
    monkeypatch.setattr(arms, "_module_present", lambda module: False)
    missing = arms.resolve_arm("core_01_05")
    assert not missing.available
    assert "模块未交付" in missing.unavailable_reason


def test_unavailable_environment_produces_no_numbers(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """产品当前无法导入时只产出状态说明, 不产出实验数字。"""
    monkeypatch.setattr(cli, "product_import_error", lambda: "ImportError: boom")
    out_dir = tmp_path / "broken-env"
    code = cli.main(["--arm", "baseline", "--out-dir", str(out_dir)])
    assert code == 0
    payload = json.loads((out_dir / "results.json").read_text(encoding="utf8"))
    assert payload["status"] == "environment_unavailable"
    assert "metrics" not in payload
    assert (out_dir / "report.md").exists()


def test_product_import_guard_actually_imports(monkeypatch: Any) -> None:
    """环境守卫必须真的去导入产品（防止被 lint 规则删成空实现）。"""
    import importlib

    def fake_import(name: str) -> Any:
        raise ImportError(f"cannot import {name}")

    monkeypatch.setattr(importlib, "import_module", fake_import)
    message = cli.product_import_error()
    assert message is not None
    assert "ImportError" in message
    assert "cannot import" in message


@requires_product
def test_single_case_can_be_reproduced(tmp_path: Path) -> None:
    """失败案例可以只跑一道题, 便于最小复现。"""
    out_dir = tmp_path / "single"
    code = cli.main(
        ["--arm", "baseline", "--out-dir", str(out_dir), "--case", "cf-move-paraphrase"]
    )
    assert code == 0
    payload = json.loads((out_dir / "results.json").read_text(encoding="utf8"))
    assert payload["corpus"]["cases"] == 1
    assert payload["cases"][0]["case_id"] == "cf-move-paraphrase"


def test_frozen_run_reproduces_frozen_verdicts() -> None:
    """冻结的逐条记录必须能重算出冻结的判定与指标（评分器确定性）。

    这条用上次成功运行的落盘产物做金标准: 不依赖被测产品, 因此即使产品正在
    被别的方向改动, 也能守住「评分器没有偷偷变」。
    """
    results_dir = (
        Path(__file__).resolve().parents[1] / "benchmarks" / "results" / "memory-api-eval-1214"
    )
    records_path = results_dir / "records.json"
    verdicts_path = results_dir / "verdicts.jsonl"
    if not records_path.exists() or not verdicts_path.exists():
        pytest.skip("尚无冻结运行的产物")
    records = json.loads(records_path.read_text(encoding="utf8"))
    frozen = [
        CaseVerdict.from_dict(json.loads(line))
        for line in verdicts_path.read_text(encoding="utf8").splitlines()
        if line.strip()
    ]
    cases = load_cases(CASES_PATH)
    gold = load_gold(GOLD_PATH)
    recomputed = verdicts_from_records(cases, gold, records)
    assert len(recomputed) == len(frozen)
    for new, old in zip(recomputed, frozen, strict=True):
        assert new.case_id == old.case_id
        assert new.passed == old.passed
        assert new.verdict if hasattr(new, "verdict") else new.passed == old.passed
        for probe_new, probe_old in zip(new.probes, old.probes, strict=True):
            assert probe_new.verdict == probe_old.verdict
            assert probe_new.reasons == probe_old.reasons
    frozen_metrics = {
        metric["name"]: metric
        for metric in json.loads((results_dir / "results.json").read_text(encoding="utf8"))[
            "metrics"
        ]
    }
    for metric in compute_metrics(recomputed, records):
        stored = frozen_metrics[metric.name]
        assert metric.numerator == stored["numerator"]
        assert metric.denominator == stored["denominator"]


@requires_product
def test_results_are_persisted(tmp_path: Path) -> None:
    """原始记录、判定、指标与报告都要落盘且能读回。"""
    out_dir = tmp_path / "run"
    code = cli.main(["--arm", "baseline", "--out-dir", str(out_dir)])
    assert code == 0
    for name in ("records.jsonl", "verdicts.jsonl", "summary.csv", "results.json", "report.md"):
        assert (out_dir / name).exists(), name
    records = [
        json.loads(line)
        for line in (out_dir / "records.jsonl").read_text(encoding="utf8").splitlines()
        if line.strip()
    ]
    assert records
    verdicts = [
        json.loads(line)
        for line in (out_dir / "verdicts.jsonl").read_text(encoding="utf8").splitlines()
        if line.strip()
    ]
    assert verdicts
    restored = [CaseVerdict.from_dict(item) for item in verdicts]
    assert restored[0].case_id == verdicts[0]["case_id"]
    payload = json.loads((out_dir / "results.json").read_text(encoding="utf8"))
    assert payload["official_score"] is None
    assert payload["recompute_from_records_identical"] is True


def test_baseline_freeze_records_environment() -> None:
    """基线冻结要记录源码版本、环境、输入摘要与评分器版本。"""
    freeze = capture_baseline(cases_path=CASES_PATH, gold_path=GOLD_PATH, arm="baseline")
    assert freeze["inputs"]["scorer_version"]
    assert freeze["inputs"]["cases_digest"]
    assert freeze["runtime"]["python"]
    assert "source" in freeze


# ---------------------------------------------------------------- 评分答案隔离


@requires_product
def test_requests_never_carry_answer_fields(replayed: dict[str, Any]) -> None:
    """发给被测系统的请求里不得出现任何评分字段。"""
    for record in replayed["records"]:
        request = record["request"]
        assert not set(request) & ANSWER_ONLY_KEYS
        for message in request.get("messages", []):
            assert not set(message) & ANSWER_ONLY_KEYS


def test_case_file_has_no_answer_fields(corpus: tuple[list[Any], dict[str, Any]]) -> None:
    """题目文件本身不含答案字段。"""
    cases, _ = corpus
    for case in cases:
        for side in (case.left, case.right):
            for add in side.adds:
                assert not set(add) & ANSWER_ONLY_KEYS
            for search in side.searches:
                assert not set(search["request"]) & ANSWER_ONLY_KEYS


@requires_product
def test_report_writes_readable_summary(tmp_path: Path) -> None:
    """报告是给人看的: 含指标、逐题结果与复现命令。"""
    out_dir = tmp_path / "report"
    cli.main(["--arm", "baseline", "--out-dir", str(out_dir)])
    text = (out_dir / "report.md").read_text(encoding="utf8")
    assert "成对全对率" in text
    assert "official_score" in text
    assert "复现" in text
    assert report.EVALUATION_TYPE in text
