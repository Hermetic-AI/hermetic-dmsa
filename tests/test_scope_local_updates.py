"""01 的公开接口、历史坐标和来源回归。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from dmsa.memory.coding import SearchPolicy, SourceMessage
from dmsa.memory.kernel.scope_revision import replay_sources, revision_changes, visible_claims

WORK = (("day_class", "workday"),)
REST = (("day_class", "weekend"),)
POLICY = SearchPolicy(scope_revision=1, support_state=1, source_span=1, recheck=1, evidence_sets=1)
AMOUNT = "华东地区出差住宿标准"
COFFEE = "工作日我喝咖啡。"
MILK = "工作日改喝牛奶。"
BACK = "工作日改喝咖啡。"


def add(mem: CodingMemory, rid: str, text: str, month: int = 3) -> None:
    stamp = int(datetime(2026, month, 12).timestamp())
    mem.add(rid, "u", "s", [SourceMessage("user", text, stamp)])


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("first", "second", "q1", "q2", "v1", "v2"),
    [
        (
            "Ann lives in Paris.",
            "Anna lives in Berlin.",
            "Where does Ann live?",
            "Where does Anna live?",
            "Paris",
            "Berlin",
        ),
        ("张明住在北京。", "张明远住在上海。", "张明住在哪？", "张明远住在哪？", "北京", "上海"),
    ],
)
def test_names(
    tmp_path: Path, reverse: bool, first: str, second: str, q1: str, q2: str, v1: str, v2: str
) -> None:
    mem = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        with TestClient(create_app(mem, "local"), headers={"X-Api-Key": "local"}) as client:
            sources = [("u", first), ("u", second), ("v", first.replace(v1, v2))]
            for i, (user, text) in enumerate(reversed(sources) if reverse else sources):
                res = client.post(
                    "/add",
                    json={
                        "user_id": user,
                        "request_id": str(i),
                        "session_id": "s",
                        "messages": [{"role": "user", "content": text}],
                    },
                )
                assert res.status_code == 200
            extra: list[tuple[str, str]] = []
            for _ in range(2):
                for user, q, want, other in (
                    ("u", q1, v1, v2),
                    ("u", q2, v2, v1),
                    ("v", q1, v2, v1),
                ):
                    response = client.post(
                        "/search", json={"user_id": user, "query": q, "top_k": 5}
                    )
                    assert response.status_code == 200
                    bodies = [hit["content"] for hit in response.json()["data"]]
                    assert any(want in body for body in bodies)
                    extra.extend((q, body) for body in bodies if other in body)
            assert not extra
            assert revision_changes(mem.store.db, "u") == []
    finally:
        mem.close()


@pytest.mark.parametrize(
    ("old", "rename", "new", "name", "before", "after"),
    [
        (
            "Ann lives in Paris.",
            "Ann 更名为 Anna。",
            "Anna lives in Berlin.",
            "anna",
            "paris",
            "berlin",
        ),
        ("张明住在北京。", "张明改名为张华。", "张华住在南京。", "张华", "北京", "南京"),
    ],
)
def test_rename(old: str, rename: str, new: str, name: str, before: str, after: str) -> None:
    mem = CodingMemory(":memory:")
    for i, t in enumerate((old, rename, new)):
        add(mem, str(i), t)
    db = mem.store.db
    assert not visible_claims(db, "u", subject=name, known_rev=1)
    assert [v.value for v in visible_claims(db, "u", subject=name, known_rev=2)] == [before]
    assert [v.value for v in visible_claims(db, "u", subject=name)] == [after]
    assert visible_claims(db, "u", relation="rename")[0].body == rename
    assert len(revision_changes(db, "u")) == 1
    mem.close()


def test_ambiguous() -> None:
    mem = CodingMemory(":memory:")
    for i, text in enumerate(
        (
            "Ann lives in Paris.",
            "Anna lives in Berlin.",
            "Ann 更名为 Anna。",
            "她住在北京。",
            "张明换发证件。",
            "国内标准500元。",
            "海外标准500元。",
            "改成600元。",
        )
    ):
        add(mem, str(i), text)
    db = mem.store.db
    assert not revision_changes(db, "u")
    assert visible_claims(db, "u", relation="rename")[0].modality == "uncertain"
    assert {c.value for c in visible_claims(db, "u") if c.modality == "uncertain"} >= {
        "北京",
        "600元",
    }
    mem.close()


def test_retry_restart(tmp_path: Path) -> None:
    mem = CodingMemory(tmp_path / "db", policy=POLICY)
    add(mem, "a", COFFEE)
    add(mem, "b", "周末我喝茶。")
    add(mem, "c", MILK)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: add(mem, "d", BACK), range(8)))
    events = revision_changes(mem.store.db, "u")
    mem.close()
    mem = CodingMemory(tmp_path / "db", policy=POLICY)
    add(mem, "d", BACK)
    db = mem.store.db
    assert db.execute("SELECT count(*) FROM requests").fetchone()[0] == 4
    assert events == revision_changes(db, "u")
    assert [(e["old"]["value"], e["new"]["value"]) for e in events] == [
        ("咖啡", "牛奶"),
        ("牛奶", "咖啡"),
    ]
    for rev, want in ((2, "咖啡"), (3, "牛奶"), (4, "咖啡")):
        assert [c.value for c in visible_claims(db, "u", known_rev=rev, context=WORK)] == [want]
        assert [c.value for c in visible_claims(db, "u", known_rev=rev, context=REST)] == ["茶"]
    hits = mem.search("工作日我喝什么？", "u", 5)
    assert hits
    assert all(BACK.rstrip("。") in h.content for h in hits)
    mem.close()


@pytest.mark.parametrize(
    "negative",
    [
        "改成480元好吗？",
        "其他部门改480元。",
        AMOUNT + "不是改为480元吗？",
        "其他部门住宿标准改为480元。",
    ],
)
def test_confirmation(negative: str) -> None:
    mem = CodingMemory(":memory:", policy=POLICY)
    add(mem, "a", AMOUNT + "为450元。")
    add(mem, "b", AMOUNT + "可能改为480元。")
    add(mem, "c", negative)
    db = mem.store.db
    assert not revision_changes(db, "u")
    add(mem, "d", AMOUNT + "正式改为480元。")
    for rev, want in ((2, "450元"), (3, "450元"), (4, "480元")):
        assert [
            v.value
            for v in visible_claims(db, "u", subject="出差住宿", known_rev=rev)
            if v.modality != "uncertain"
        ] == [want]
    assert revision_changes(db, "u")[0]["old"]["value"] == "450元"
    mem.close()


def test_window_and_history() -> None:
    mem = CodingMemory(":memory:")
    add(mem, "a", "我喝咖啡。")
    add(mem, "b", "下月开始工作日改喝牛奶。")
    add(mem, "c", "只在四月工作日改喝果汁。")
    add(mem, "d", "五月才得知三月工作日改喝豆浆。", 5)
    db = mem.store.db
    for day, rev, want in (
        ("03-31", 3, "咖啡"),
        ("04-01", 2, "牛奶"),
        ("04-01", 3, "果汁"),
        ("04-30", 4, "果汁"),
        ("05-01", 4, "牛奶"),
        ("03-01", 4, "豆浆"),
        ("02-28", 4, "咖啡"),
        ("03-31", 4, "豆浆"),
    ):
        for ctx, value in ((WORK, want), (REST, "咖啡")):
            rows = visible_claims(db, "u", context=ctx, valid_at="2026-" + day, known_rev=rev)
            assert [v.value for v in rows] == [value], (day, rev, ctx)
    assert all(e["op"] == "EXCEPT" for e in revision_changes(db, "u"))
    mem.close()


def test_sources_and_clauses() -> None:
    mem = CodingMemory(":memory:")
    for i, text in enumerate(
        (COFFEE, "我喜欢在工作日喝咖啡。", "周末我喝茶。", "工作日改喝牛奶，周末改喝果汁。")
    ):
        add(mem, str(i), text)
    db = mem.store.db
    assert db.execute("SELECT count(*) FROM scope_claims WHERE value='咖啡'").fetchone()[0] == 2
    assert [v.value for v in visible_claims(db, "u", context=WORK)] == ["牛奶"]
    assert [v.value for v in visible_claims(db, "u", context=REST)] == ["果汁"]
    mem.close()


def test_replay_gaps() -> None:
    mem = CodingMemory(":memory:")
    add(mem, "a", COFFEE)
    mem.add("b", "u", "s", [SourceMessage("user", MILK)])
    add(mem, "c", BACK)
    db = mem.store.db
    db.execute("DELETE FROM messages WHERE request_id='c'")
    rows = replay_sources(db, "u")
    assert [r["status"] for r in rows] == ["available", "missing_time", "missing_source"]
    assert rows[2]["content"] is None
    assert not replay_sources(db, "other")
    mem.close()


@pytest.mark.parametrize("reverse", [False, True])
def test_exact_views(reverse: bool) -> None:
    mem = CodingMemory(":memory:")
    sources = [("张明", "北京"), ("张明远", "上海")]
    for i, (name, city) in enumerate(reversed(sources) if reverse else sources):
        add(mem, str(i), f"{name}住在{city}。")
    for _ in range(2):
        for name, city in sources:
            assert [c.value for c in visible_claims(mem.store.db, "u", subject=name)] == [city]
    mem.close()


def test_same_value_window() -> None:
    mem = CodingMemory(":memory:")
    add(mem, "a", "国内住宿上限为450元。")
    add(mem, "b", "只在四月，国内住宿上限改为450元。")
    views = visible_claims(mem.store.db, "u")
    assert [(v.value, v.valid_to) for v in views] == [("450元", ""), ("450元", "2026-05-01")]
    mem.close()
