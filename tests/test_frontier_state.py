"""临时库对照实验，覆盖项目状态、时间坐标、协同贡献和授权窗口。"""

from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from benchmarks.pair_utility import demo, report
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.pair_utility import Trial, evaluate_holdout, learn, run_trial
from dmsa.gradient.policy import OfflineRSIError
from dmsa.gradient.task_gate import task_cases
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

CORE = SearchPolicy(scope_revision=1, support_state=1)
FULL = replace(CORE, recheck=1, evidence_sets=1, source_span=1)
ORIGINAL = "星帆项目的发布安排：每周五发布，必须先通过回归测试。"
UPDATE = "星帆项目的发布日改成周三，其他要求不变。"
OTHER = "云帆项目的发布日改成周一。"
Q = "帮我按最新约定准备星帆项目的上线清单。"


def _client(m: CodingMemory) -> TestClient:
    return TestClient(create_app(m, "local", IntegratedRSI(m)), headers={"X-API-Key": "local"})


def _add(c: TestClient, i: int, text: str, repo: str = "") -> None:
    r = c.post(
        "/add",
        json={
            "user_id": "u",
            "repo": repo,
            "request_id": str(i),
            "session_id": str(i),
            "messages": [
                {
                    "role": "user",
                    "content": text,
                    "timestamp": int(datetime(2026, 3, 12).timestamp()),
                }
            ],
        },
    )
    assert r.status_code == 200


def _query(c: TestClient, query: str = Q, **extra: Any) -> dict[str, Any]:
    response = c.post(
        "/search", json={"user_id": "u", "query": query, "options": ["task_state"], **extra}
    )
    assert response.status_code == 200
    return dict(response.json())


@pytest.mark.parametrize("policy", [SearchPolicy(), CORE, FULL])
def test_effective_fields(tmp_path: Path, policy: SearchPolicy) -> None:
    path = tmp_path / "state.sqlite"
    with closing(CodingMemory(path, policy=policy)) as m, _client(m) as c:
        for i, text in enumerate((ORIGINAL, UPDATE, OTHER)):
            _add(c, i, text)
        _add(c, 4, UPDATE.replace("周三", "周四"), "second")
        result = _query(c)
        assert result["state"]["status"] == "certain"
        assert {x["value"] for x in result["data"]} == {"周三", "通过回归测试"}
        for x in result["data"]:
            row = m.store.db.execute("select text from chunks where id=?", (x["id"],)).fetchone()
            assert row[0][x["start"] : x["end"]] == x["content"]
        assert _query(c, known_at_revision=1)["data"][0]["value"] == "每周五"
        assert _query(c, known_at_revision=0)["data"] == []
        assert _query(c, user_id="other")["data"] == []
        assert _query(c, top_k=1)["state"]["status"] == "insufficient_budget"
        assert _query(c, "星帆项目周几发布？", top_k=1)["data"][0]["value"] == "周三"
        assert "state" not in _query(c, options=[])
    with closing(CodingMemory(path, policy=policy)) as m, _client(m) as c:
        assert _query(c) == result


@pytest.mark.parametrize("days", [("三", "四"), ("四", "三")])
def test_ambiguous_only_for_date(tmp_path: Path, days: tuple[str, str]) -> None:
    with closing(CodingMemory(tmp_path / "case")) as m, _client(m) as c:
        for i, day in enumerate(days):
            _add(c, i, f"星帆项目周{day}发布，必须先通过回归测试。")
        result = _query(c)
        assert result["state"] == {
            "subject": "星帆项目",
            "check": ["日期"],
            "missing": [],
            "status": "partial",
        }
        assert [x["content"] for x in result["data"]] == ["必须先通过回归测试"]
        assert _query(c, "星帆项目要求是什么？")["state"]["check"] == []
        assert _query(c, "星帆项目哪天发布？")["data"] == []
        _add(c, 3, "星帆项目的发布日更正为周六。")
        assert _query(c, "星帆项目哪天发布？")["data"][0]["value"] == "周六"


def test_explicit_fields_and_unknown_revision(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "case")) as m, _client(m) as c:
        _add(c, 1, "蓝鲸项目：地点=东厅，负责人=陈晨。")
        _add(c, 2, "蓝鲸项目的地点改为西厅。")
        assert {x["value"] for x in _query(c, "蓝鲸项目状态")["data"]} == {"陈晨", "西厅"}
        _add(c, 3, "蓝鲸项目的安排取消。")
        assert _query(c, "蓝鲸项目状态")["state"]["status"] == "unparsed"
        for query in ("哪天？", "蓝鲸项目和星帆项目哪天发布？"):
            r = c.post("/search", json={"user_id": "u", "query": query, "options": ["task_state"]})
            assert r.status_code == 422


def test_rsi_date_and_replay(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "date", policy=CORE)) as m, _client(m) as c:
        _add(c, 1, "我喝咖啡。")
        _add(c, 2, "只在四月工作日改喝牛奶。")
        for day, want in [("2026-04-13", "牛奶"), ("2026-05-11", "咖啡")]:
            body = _query(c, "工作日我喝什么？", options=[], valid_at=day, task_id=day)
            assert want in body["data"][0]["content"]
            with closing(RetrievalFeedbackStore(m.store.path)) as store:
                store.feedback("u", body["trace_id"], "success", "unknown", [body["data"][0]["id"]])
                assert store.cases("u")[0].valid_at == day
                tasks = task_cases("u", store.traces("u"), store.labels("u"), {day: "success"})
                assert tasks[0].to_replay_case().valid_at == day


@pytest.mark.parametrize("policy", [CORE, FULL])
def test_signatures_survive_noise(tmp_path: Path, policy: SearchPolicy) -> None:
    with closing(CodingMemory(tmp_path / "long", policy=policy)) as m, _client(m) as c:
        _add(c, 1, "青禾社的桌布只授权黄雨一人拍板。")
        _add(c, 2, "黄雨签字选定青禾社的桌布为白色。")
        q = "我要核对青禾社的桌布，只引授权规则和有权人签字的选择。"
        _add(c, 3, "气象笔记\n今天晴天。")
        _add(c, 4, "天" * 601)
        assert len(_query(c, q, options=[])["data"]) == 2
        m.add("log", "u", "log", [SourceMessage("user", f"随笔日志编号{i}。") for i in range(250)])
        assert m.store.db.execute("select count(*) from chunks").fetchone()[0] > 240
        assert len(_query(c, q, options=[])["data"]) == 2
        _add(c, 5, "通知\n青禾社的桌布审批权已撤销。")
        assert not _query(c, q, options=[])["data"]
        assert len(_query(c, q, options=[], known_at_revision=2)["data"]) == 2


def test_unconfirmed_success(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "a")) as m:
        for i in range(3):
            m.add(str(i), "u", str(i), [SourceMessage("assistant", f"Cache service disk {i}")])
        rsi = IntegratedRSI(m)
        row = rsi.search("Cache service disk", "u", 5, "t")
        assert len(row["data"]) == 3
        result = rsi.record_task_result("u", "t", row["trace_id"], "success")
        assert result["attribution"]["verified"] == []
        assert all(x["state"] == "neutral" for x in m.governance.trust_report("u"))


def test_four_way() -> None:
    trial = demo()[0]
    assert trial.interaction == 1
    assert report([trial])["pairs"][0]["recommendation"] == "observe"
    trials = [replace(trial, task=str(i)) for i in range(3)]
    assert report(trials)["pairs"][0]["recommendation"] == "candidate"
    redundant = replace(trial, only_a=True, only_b=True)
    loss = replace(trial, only_a=True, both=False)
    assert redundant.interaction == loss.interaction == -1
    assert report([redundant])["pairs"][0]["lost_single"] == 0
    assert report([loss])["pairs"][0]["recommendation"] == "review"
    assert len(learn([trial, replace(trial, budget=10), replace(trial, reader="other")])) == 3
    with pytest.raises(OfflineRSIError):
        learn([trial, trial])
    with pytest.raises(OfflineRSIError):
        Trial("task", "reader", "a", "a", 10, False, False, False, True)
    calls = []

    def judge(ids: tuple[str, ...], budget: int) -> bool:
        calls.append((ids, budget))
        return not ids

    bad = run_trial("task", "reader", "a", "b", 128, judge)
    assert calls == [((), 128), (("a",), 128), (("b",), 128), (("a", "b"), 128)]
    assert report([bad])["pairs"][0]["harmed"] == 1


def test_pair_holdout() -> None:
    seed = Trial("one", "r", "day", "rule", 128, False, False, False, True)
    train = [replace(seed, task=str(i)) for i in range(3)]
    holdout = [
        seed,
        replace(seed, task="two", empty=True, both=False),
        replace(seed, task="three", reader="x"),
    ]
    metrics = evaluate_holdout(train, holdout)
    assert metrics["used"] == 2
    assert metrics["unknown"] == 1
    assert metrics["rescued"] == metrics["harmed"] == 1
    assert metrics["net"] == 0
    for bad in (train, [], [seed, seed]):
        with pytest.raises(OfflineRSIError):
            evaluate_holdout(train, bad)


def test_no_implicit_requirement(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "one")) as m, _client(m) as c:
        _add(c, 1, UPDATE)
        assert _query(c)["state"]["missing"] == ["要求"]
        assert _query(c, "星帆项目的负责人是谁？")["state"]["check"] == ["负责人"]
        assert _query(c, "星帆项目的负责人是谁？")["data"] == []
