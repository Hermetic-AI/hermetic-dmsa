"""06 定向回归：判分、原始记录缺陷、输入冻结及开关隔离。"""

from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from benchmarks.memory_api.arms import POLICY_SWITCHES, resolve_arm
from benchmarks.memory_api.cli_run import _run_once
from benchmarks.memory_api.compare import compare_runs, verdicts_from_records
from benchmarks.memory_api.corpus import DATA_DIR, write_v2
from benchmarks.memory_api.gold_models import ProbeGold
from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.metrics import compute_metrics
from benchmarks.memory_api.metrics_extra import duplicate_hit_metric, net_new_evidence_metric
from benchmarks.memory_api.relation import relation_ok
from benchmarks.memory_api.replay import feature_environment
from benchmarks.memory_api.spec import digest, load_cases, load_gold, match_gold, operation_plan
from benchmarks.memory_api.verdicts import CaseVerdict, ProbeVerdict

DATE = ProbeGold(required=(("19",),), forbidden_current=("12",))
V2 = DATA_DIR.parent / "eval06_delivery/v2"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("[request=12 session=s message=abcd12 chars=0:12 role=user outcome=unknown]19日", "pass"),
        ("[source=abc19]", "fail"),
        ("[request=0][path=19日][symbol=19日]", "fail"),
        ("[source=19][历史]12日已作废，19日", "pass"),
        ("[disputed]\n19日", "pending"),
        ("[message=19]", "fail"),
        ("119th", "fail"),
        ("19元", "fail"),
        ("19.5日", "fail"),
        ("2019日", "fail"),
        ("19日", "pass"),
        ("[预约19日]", "pass"),
        ("[仅历史]19日", "pending"),
        ("[有争议]19日", "pending"),
        ("原定12日已作废，当前19日", "pass"),
        ("12日、19日", "fail"),
        ("The 19th of March.", "pass"),
        ("The 19th of April.", "fail"),
        ("4月19日", "fail"),
        ("[source=abc12] [仅历史]12日。现在19日", "pass"),
        ("[编号19]", "fail"),
        ("19th 12th", "fail"),
        ("12日已取消，19日", "pass"),
    ],
)
def test_date(body: str, expected: str) -> None:
    v = judge_probe("x", "left", "p_appt", [{"content": body}], DATE)
    assert v.verdict == expected
    if body.startswith("[预约"):
        assert v.text == body


@pytest.mark.parametrize(
    ("hits", "error", "count", "verdict"),
    [
        ([], None, 0, "fail"),
        ([], "HTTP 500", 0, "error"),
        (None, None, 0, "missing"),
        ([{"content": "500元"}], None, 1, "fail"),
        ([{"content": "500元 650元"}], None, 2, "pass"),
        ([{"content": "500元 650日"}], None, 1, "fail"),
        ([{"content": "500元 [有争议]650元"}], None, 1, "pending"),
    ],
)
def test_denominators(hits: Any, error: str | None, count: int, verdict: str) -> None:
    g = ProbeGold(required=(("500", "五百元"), ("650",)))
    v = judge_probe("x", "left", "p_limit", hits, g, error)
    assert v.verdict == verdict
    ms = {m.name: m for m in compute_metrics([CaseVerdict("x", "stable", False, (), (v,))], [])}
    cov = ms["required_evidence_coverage"]
    assert (cov.numerator, cov.denominator) == (count, 2)
    assert ms["empty_response_rate"].numerator == int(hits == [] and not error)
    assert ms["error_rate"].numerator == int(error is not None)
    assert ms["missing_rate"].numerator == int(hits is None)
    assert ProbeVerdict.from_dict(v.to_dict()) == v


def test_abstain_and_head() -> None:
    g = ProbeGold(allow_empty=True)
    assert judge_probe("x", "left", "p", [], g).passed
    assert not judge_probe("x", "left", "p", None, g).passed
    assert not judge_probe("x", "left", "p", [{"content": "猜测"}], g).passed
    assert not judge_probe(
        "x", "left", "p", [], ProbeGold(required=(("a",),), allow_empty=True)
    ).passed
    v = judge_probe("x", "left", "p_appt", [{"content": "19日"}, {"content": "12日"}], DATE)
    assert v.first_hit_valid
    assert not v.passed
    assert v.stale_leaks
    assert not judge_probe("x", "left", "p_appt", [{"content": "19日，12日"}], DATE).first_hit_valid
    assert net_new_evidence_metric([]).value is None
    assert duplicate_hit_metric([{"op": "search", "hits": [{"content": "x"}] * 5}]).value == 1


def test_v2_contract(tmp_path: Path) -> None:
    output = tmp_path / "v2"
    write_v2(output)
    for f in V2.glob("*.jsonl"):
        assert f.read_bytes() == (output / f.name).read_bytes()
    for prefix, n in (("dev", 25), ("loan", 1)):
        cases = load_cases(output / f"{prefix}_cases.jsonl")
        gold = load_gold(output / f"{prefix}_gold.jsonl")
        match_gold(cases, gold)
        assert len(cases) == n
        assert "cf-sets-crowded-budget" not in gold
    c = load_cases(output / "dev_cases.jsonl")
    g = load_gold(output / "dev_gold.jsonl")
    noise, scope = c[-2:]

    def response(text: str) -> dict[str, list[dict[str, str]]]:
        return {"p": [{"content": text}]}

    a = response("国内住宿默认500元。北京四月住宿650元。")
    b = response("国内住宿默认500 yuan。北京四月住宿650 yuan。")
    assert judge_case(noise, g[noise.case_id], a, b).passed
    assert not judge_case(
        noise, g[noise.case_id], a, response("国内住宿默认650元。北京四月住宿500元。")
    ).passed
    rule = response("普通出差650元，培训500元。")
    assert judge_case(scope, g[scope.case_id], rule, rule).passed
    assert not judge_case(scope, g[scope.case_id], rule, response("培训650元。")).passed


def test_weekday_inflection() -> None:
    g = ProbeGold(required=(("Wednesday",),))
    assert judge_probe("x", "left", "p", [{"content": "on Wednesdays."}], g).passed
    assert not judge_probe("x", "left", "p", [{"content": "WednesdayXYZ"}], g).passed


def test_relation_conflicts() -> None:
    a = ProbeVerdict("x", "left", "p", "pass", current_values=("A", "B"))
    b = ProbeVerdict("x", "right", "p", "pass", current_values=("A", "C"))
    assert not relation_ok("invariance", [a], [b])[0]
    assert not relation_ok("change", [a], [a])[0]
    assert not relation_ok("support_added", [a], [b])[0]


@pytest.fixture(scope="module")
def sample(tmp_path_factory: pytest.TempPathFactory) -> Any:
    cases = [c for c in load_cases(DATA_DIR / "cases.jsonl") if c.case_id == "cf-gap-then-support"]
    gold = load_gold(DATA_DIR / "gold.jsonl")
    rows, _, _ = _run_once(cases, gold, tmp_path_factory.mktemp("eval06"))
    # 独立合成一份可通过的响应，再逐项破坏，不作为真实产品结果。
    for r in rows:
        if r["op"] == "search":
            hits = [] if r["side"] == "left" else [{"content": "business class"}]
            r.update(hits=hits, hit_count=len(hits), response_digest=digest({"data": hits}))
    assert len(rows) == len(operation_plan(cases))
    v = verdicts_from_records(cases, gold, rows)
    assert v[0].passed
    assert compare_runs(v, v, rows, rows)["comparable"]
    assert CaseVerdict.from_dict(v[0].to_dict()) == v[0]
    return cases, gold, rows


@pytest.mark.parametrize(
    "damage",
    [
        "right_only",
        "missing_side",
        "add_twice",
        "search_twice",
        "reverse",
        "side",
        "id",
        "index",
        "status",
        "failed_add",
        "failed_search",
        "policy",
        "features",
        "config_digest",
        "run_id",
        "request",
        "request_digest",
        "response_digest",
        "count",
        "no_hits",
        "empty",
        "wrong_arm",
    ],
)
def test_invalid_runs(sample: Any, damage: str) -> None:
    cases, gold, original = sample
    rows = deepcopy(original)
    if damage == "right_only":
        rows = rows[-1:]
    elif damage == "missing_side":
        rows = rows[2:]
    elif damage == "add_twice":
        rows.insert(0, rows[0])
    elif damage == "search_twice":
        rows.append(rows[-1])
    elif damage == "reverse":
        rows.reverse()
    elif damage == "id":
        rows[-1]["probe_id"] = "wrong"
    elif damage == "index":
        rows[0]["index"] = 1
    elif damage == "status":
        rows[0]["status_code"] = 503
    elif damage == "failed_add":
        rows[0]["success"] = False
    elif damage == "failed_search":
        rows[1]["status_code"] = 500
    elif damage == "count":
        rows[-1]["hit_count"] = 0
    elif damage == "no_hits":
        del rows[1]["hits"]
    elif damage == "empty":
        rows = []
    elif damage == "wrong_arm":
        for row in rows:
            alt = dict.fromkeys(POLICY_SWITCHES, 1)
            row.update(policy=alt, features=alt, config_digest=digest(alt))
    else:
        rows[-1][damage] = "wrong"
    v = verdicts_from_records(cases, gold, rows, expected_policy=original[0]["policy"])
    assert v[0].integrity
    assert not v[0].passed
    assert not compare_runs(v, v, rows, rows)["comparable"]
    assert len(v[0].probes) == 2
    assert not compare_runs([], v, None, rows)["comparable"]


def test_reset_and_new_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    off = resolve_arm("baseline").env()
    assert len(off) == 5
    assert set(off.values()) == {"0"}
    for key in off:
        monkeypatch.setenv(key, "1")
    with feature_environment({}):
        assert all(os.environ[k] == "0" for k in off)
    cases = load_cases(DATA_DIR / "cases.jsonl")[:1]
    gold = load_gold(DATA_DIR / "gold.jsonl")
    first, v, _ = _run_once(cases, gold, tmp_path, off)
    second, w, _ = _run_once(cases, gold, tmp_path, off)
    assert first[0]["run_id"] != second[0]["run_id"]
    assert len(list(tmp_path.glob("*.sqlite"))) == 4
    assert all(r["features"] == dict.fromkeys(POLICY_SWITCHES, 0) for r in first + second)
    assert all(os.environ[k] == "1" for k in off)
    assert compare_runs(v, w, first, second)["comparable"]
    assert not compare_runs(v, w, second, first)["comparable"]


def test_regenerate_seen(tmp_path: Path) -> None:
    """隔离重建，不触碰共享目录；忽略平台换行后应与原始题目一致。"""
    from benchmarks.memory_api.corpus import write_corpus

    write_corpus(tmp_path)
    for prefix in ("", "confirmation_", "confirmation_extra_"):
        for stem in ("cases", "gold"):
            name = f"{prefix}{stem}.jsonl"
            assert (tmp_path / name).read_text("utf8") == (DATA_DIR / name).read_text("utf8")


def test_baseline_file(sample: Any, tmp_path: Path) -> None:
    """比较必须核对基线声明及原始证据，未决不排名。"""
    import json
    from dataclasses import replace

    from benchmarks.memory_api.cli_run import _comparison_from_file

    cases, gold, rows = sample
    v = verdicts_from_records(cases, gold, rows)
    path = tmp_path / "results.json"
    assert _comparison_from_file(path, v, rows) is None
    data = {
        "arm": resolve_arm("baseline").to_dict(),
        "features_observed": rows[0]["features"],
        "cases": [x.to_dict() for x in v],
    }
    path.write_text(json.dumps(data), "utf8")
    (tmp_path / "records.json").write_text(json.dumps(rows), "utf8")
    assert (_comparison_from_file(path, v, rows) or {})["comparable"]
    data["arm"] = resolve_arm("full").to_dict()
    path.write_text(json.dumps(data), "utf8")
    assert not (_comparison_from_file(path, v, rows) or {})["comparable"]
    pending = replace(v[0], probes=(replace(v[0].probes[0], verdict="pending"),))
    assert not compare_runs(v, [pending], rows, rows)["comparable"]
