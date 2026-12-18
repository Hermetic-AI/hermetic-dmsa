"""01 × 05 联调：经真实入口读写，所有库都位于临时目录。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.temporal import AsOf
from tests.support_state_support import body, client, http_add, http_find

POLICY = SearchPolicy(scope_revision=1, support_state=1, recheck=1, source_span=1, evidence_sets=1)
WORK = "工作日我喝什么？"
REST = "周末我喝什么？"
FIRST = "工作日我喝咖啡。"
SECOND = "工作日改喝牛奶。"


@pytest.mark.parametrize("reverse", [False, True])
def test_http_people(tmp_path: Path, reverse: bool) -> None:
    """中文姓名按出现位置消歧，独立提到两个姓名时都保留。"""
    mem = CodingMemory(tmp_path / "people", policy=POLICY)
    messages = [
        "张明住在北京。",
        "张明远住在上海。",
        "李华住在天津。",
        "Ann lives in Paris.",
        "Anna lives in Berlin.",
    ]
    try:
        with client(mem) as http:
            for i, t in enumerate(messages[::-1] if reverse else messages):
                http_add(http, str(i), t)
            questions = [
                "张明住在哪？",
                "请问张明远住在哪？",
                "李华住在哪？",
                "Where does Ann live?",
                "Where does Anna live?",
            ]
            cities = {"北京", "上海", "天津", "Paris", "Berlin"}
            for q, want in zip(questions, ["北京", "上海", "天津", "Paris", "Berlin"], strict=True):
                for _ in range(2):
                    found = " ".join(http_find(http, q, top_k=5))
                    assert {c for c in cities if c in found} == {want}
            for q in ["张明和张明远分别住在哪？", "张明远、张明住在哪？"]:
                found = " ".join(http_find(http, q))
                assert {c for c in cities if c in found} == {"北京", "上海"}
            assert not http_find(http, "张明辉住在哪？")
            http_add(http, "other", "海边散步请带防晒霜。")
            assert "防晒霜" in " ".join(http_find(http, "海边散步"))
    finally:
        mem.close()


def snapshot(mem: CodingMemory, rev: int, day: str, q: str = WORK) -> list[str]:
    result = mem.temporal.search(q, "u", 5, as_of=AsOf(revision=rev), valid_at="2026-" + day)
    return [body(h) for h in result.hits]


def test_restore_http(tmp_path: Path) -> None:
    """逐字重发必须拿到新来源，旧请求重试不能再次改回。"""
    mem = CodingMemory(tmp_path / "restore", policy=POLICY)
    try:
        with client(mem) as http:
            for i, t in enumerate([FIRST, SECOND, FIRST]):
                http_add(http, str(i), t)
                assert http_find(http, WORK) == [t]
            http_add(http, "1", SECOND)
            http_add(http, "2", FIRST)
            assert http_find(http, WORK) == [FIRST]
            assert mem.store.revision("u") == 3
            assert "request=2 " in mem.search(WORK, "u", 5)[0].content
    finally:
        mem.close()


def test_restore_concurrent(tmp_path: Path) -> None:
    """两连接并发同一请求，核对来源、重启、历史和邻近条件。"""
    path = tmp_path / "parallel"
    mem = CodingMemory(path, policy=POLICY)
    for i, t in enumerate([FIRST, "周末我喝茶。", SECOND]):
        mem.add(str(i), "u", "s", [SourceMessage("user", t)])
    other = CodingMemory(path, policy=POLICY)
    barrier = Barrier(2)

    def submit(m: CodingMemory) -> int:
        barrier.wait(timeout=10)
        return m.add("3", "u", "s", [SourceMessage("user", FIRST)])

    try:
        with ThreadPoolExecutor(2) as executor:
            assert list(executor.map(submit, [mem, other])) == [4, 4]
    finally:
        mem.close()
        other.close()
    mem = CodingMemory(path, policy=POLICY)
    try:
        assert mem.add("3", "u", "s", [SourceMessage("user", FIRST)]) == 4
        db = mem.store.db
        assert [
            tuple(r)
            for r in db.execute(
                "SELECT request_id,revision,value FROM scope_claims ORDER BY revision"
            )
        ] == [("0", 1, "咖啡"), ("1", 2, "茶"), ("2", 3, "牛奶"), ("3", 4, "咖啡")]
        assert db.execute("SELECT COUNT(*) FROM scope_overrides").fetchone()[0] == 2
        for rev, want in [(1, FIRST), (3, SECOND), (4, FIRST)]:
            assert snapshot(mem, rev, "04-01") == [want]
        for rev in (2, 3, 4):
            assert snapshot(mem, rev, "04-01", REST) == ["周末我喝茶。"]
    finally:
        mem.close()


@pytest.mark.parametrize("support", [0, 1, 2])
def test_dated_overlay(tmp_path: Path, support: int) -> None:
    """三月与五月边界、周末、以及五月才写入的三月更正。"""
    from dataclasses import replace

    mem = CodingMemory(tmp_path / "dated", policy=replace(POLICY, support_state=support))
    base = "我喝咖啡。"
    april = "只在四月工作日改喝牛奶。"
    late = "五月才得知三月工作日改喝豆浆。"
    try:
        for i, t in enumerate([base, april, late]):
            stamp = int(datetime(2026, 5 if i == 2 else 3, 12).timestamp())
            mem.add(str(i), "u", "s", [SourceMessage("user", t, stamp)])
            if i == 1:
                for day, expected in zip(
                    ["03-31", "04-01", "04-30", "05-01"], [base, april, april, base], strict=True
                ):
                    assert [body(h) for h in mem.search(WORK, "u", 5, valid_at="2026-" + day)] == [
                        expected
                    ]
        for day in ("03-31", "04-01", "04-30", "05-01"):
            for rev in (1, 2, 3):
                expected = april if rev >= 2 and day.startswith("04") else base
                if day == "03-31" and rev == 3:
                    expected = late
                assert snapshot(mem, rev, day) == [expected]
                assert snapshot(mem, rev, day, REST) == [base]
    finally:
        mem.close()
