"""05 首轮的并发、隔离、版本和升级故障注入。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

import pytest

from dmsa.memory.kernel import support_shadow as shadow
from dmsa.memory.kernel import support_store
from dmsa.memory.kernel.support_rebuild import rebuild_support
from dmsa.memory.kernel.support_verify import verify_index
from tests import test_support_proposal as sp
from tests.support_state_support import QUERY, add, memory
from tests.test_support_propagation import Chain


@pytest.fixture(autouse=True)
def cleanup():
    yield
    shadow.clear_proposal_provider()


def register(adapter):
    shadow.register_proposal_provider(adapter, model=sp.MODEL, prompt_version=sp.PROMPT)


@pytest.mark.parametrize("phase", ["queued", "dispatch", "flight", "write"])
def test_clear_boundaries(tmp_path, monkeypatch, phase):
    """两个独立连接，用屏障确定先后。任一方等待超时均算失败。"""
    path = tmp_path / "d"
    mem = sp.world(path)
    other = memory(path)
    reached, resume = Event(), Event()
    calls = []

    def pause(at):
        if phase == at:
            reached.set()
            assert resume.wait(8)

    def adapter(task):
        calls.append(task)
        pause("flight")
        return shadow.Reply(sp.VALID, task.revision)

    register(adapter)
    task = sp.task_for(mem)
    compare = shadow.compare

    def dispatch(sql):
        if sql == "BEGIN IMMEDIATE":
            pause("dispatch")

    def before_write(*args):
        result = compare(*args)
        pause("write")
        return result

    mem.store.db.set_trace_callback(dispatch)
    monkeypatch.setattr(shadow, "compare", before_write)

    def run():
        pause("queued")
        return shadow.replay(mem.store, task, timeout_s=12)

    try:
        with ThreadPoolExecutor(1) as executor:
            future = executor.submit(run)
            try:
                assert reached.wait(5)
                other.delete_scope("u")
            finally:
                resume.set()
            assert future.result(timeout=5)["reason"] == "scope cleared"
        assert len(calls) == int(phase in ("flight", "write"))
        assert not shadow.shadow_records(mem.store.db, "u")
    finally:
        mem.close()
        other.close()


def test_restart_recreate_and_revocation(tmp_path):
    path = tmp_path / "d"
    mem = sp.world(path)
    adapter = sp.fixed(sp.VALID, 0)
    register(adapter)
    old = sp.task_for(mem)
    for _ in range(3):
        mem.delete_scope("u")
    assert mem.store.revision("u") == old.revision + 3
    mem.close()
    mem = sp.world(path)
    try:
        assert shadow.replay(mem.store, old)["action"] == "discard"
        current = sp.task_for(mem)
        foreign = replace(
            current,
            mapping={
                **current.mapping,
                "W1": current.mapping["C"].replace("\x1fu\x1f", "\x1fv\x1f"),
            },
        )
        assert shadow.replay(mem.store, foreign)["reason"] == "scope mismatch"
        shadow.clear_proposal_provider()
        register(adapter)
        assert shadow.replay(mem.store, current)["action"] == "discard"
        assert not adapter.calls
        assert not shadow.shadow_records(mem.store.db, "u")
        assert shadow.replay(mem.store, sp.task_for(mem))["action"] == "shadow_only"
    finally:
        mem.close()


def test_record_keys_and_failures(tmp_path):
    mem = sp.world(tmp_path / "d")
    register(sp.fixed(sp.VALID, 0))
    task = sp.task_for(mem)
    variants = [
        task,
        replace(task, script=task.script[::-1]),
        replace(task, experiment_version="next"),
        replace(task, mapping={**task.mapping, "W1": task.mapping["P1"]}),
    ]
    assert len({t.inference_key for t in variants}) == 1
    assert len({t.key for t in variants}) == 4
    for item in [*variants, task]:
        assert shadow.replay(mem.store, item)["action"] == "shadow_only"
    before = shadow.shadow_records(mem.store.db, "u")
    assert len(before) == 4

    def fail(task):
        raise OSError

    for adapter in (sp.fixed(sp.VALID, 1), fail):
        register(adapter)
        assert shadow.replay(mem.store, task)["action"] == "discard"
    assert shadow.shadow_records(mem.store.db, "u") == before
    mem.close()


def test_corruption_report_is_read_only(tmp_path):
    chain = Chain(tmp_path / "d")
    db = chain.db
    chain.agree()
    db.execute("DELETE FROM support_current WHERE node=?", (chain.trip,))
    db.execute("UPDATE support_current SET groups='[1]' WHERE node=?", (chain.final,))
    db.execute("UPDATE support_current SET state='pending' WHERE node=?", (chain.policy,))
    db.execute(
        "UPDATE support_current SET computed_rev=computed_rev-1 WHERE node=?", (chain.approval,)
    )
    db.executemany(
        "INSERT INTO support_current VALUES(?,?,'supported','[]','supported',1)",
        [("u", "ghost"), ("v", "other")],
    )
    changes = db.total_changes
    report = verify_index(db, "u")
    assert not report["consistent"]
    assert report["extra"] == ["ghost"]
    assert report["missing"] == [chain.trip]
    assert report["wrong_groups"] == [chain.final]
    assert report["wrong_state"] == [chain.policy]
    assert report["wrong_version"] == [chain.approval]
    assert verify_index(db, "v")["extra"] == ["other"]
    assert db.total_changes == changes
    assert db.in_transaction
    db.rollback()
    assert verify_index(db, "u")["consistent"]
    chain.mem.close()


def test_history_and_watermark(tmp_path):
    chain = Chain(tmp_path / "d")
    chain.agree()
    rev = chain.mem.store.revision("u")
    before = rebuild_support(chain.db, "u", revision=rev)
    chain.mem.decide_support("u", chain.trip, "withdraw", decided_by="audit")
    assert verify_index(chain.db, "u")["stale_snapshot"]
    chain.agree()
    assert verify_index(chain.db, "u")["consistent"]
    assert rebuild_support(chain.db, "u", revision=rev) == before
    assert not verify_index(chain.db, "u", revision=rev)["consistent"]
    chain.mem.close()


def test_interrupted_upgrade(tmp_path, monkeypatch):
    mem = memory(tmp_path / "d")
    db = mem.store.db
    db.execute("DROP INDEX support_properties_revision")
    db.execute("BEGIN")
    db.execute("INSERT INTO scope_epochs VALUES('caller',7)")
    original = support_store._upgrade

    def abort(conn):
        original(conn)
        raise sqlite3.OperationalError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(support_store, "_upgrade", abort)
        with pytest.raises(sqlite3.OperationalError, match="injected"):
            support_store.ensure_support_tables(db)
    assert db.in_transaction
    assert mem.store.revision("caller") == 7
    assert not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='support_properties_revision'"
    ).fetchone()
    db.rollback()
    assert mem.store.revision("caller") == 0
    support_store.ensure_support_tables(db)
    assert db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='support_properties_revision'"
    ).fetchone()
    mem.close()


def test_search_clear_during_vectorization(tmp_path, monkeypatch):
    path = tmp_path / "d"
    mem = memory(path, support_state=1)
    add(mem, "r", sp.TRIP)
    other = memory(path)

    def clear(query):
        other.delete_scope("u")
        add(other, "r", sp.TRIP)

    monkeypatch.setattr(mem.retriever, "query_vector", clear)
    assert not mem.search(QUERY, "u", 5)
    mem.close()
    other.close()


def test_backfill_unknown_before_floor(tmp_path):
    """旧库的回填事件只证明回填版本以后的状态。"""
    chain = Chain(tmp_path / "d")
    rev = chain.mem.store.revision("u")
    chain.db.execute(
        "INSERT INTO fact_status_events VALUES('u','m','body',0,?,'revoked','audit','backfill')",
        (rev,),
    )
    chain.db.commit()
    unknown = chain.mem.resolve_support("u", [chain.trip], known_rev=rev - 1)[chain.trip]
    assert unknown.reason == "history_unknown"
    assert not unknown.visible
    with pytest.raises(shadow.SupportError, match="history_unknown"):
        rebuild_support(chain.db, "u", revision=rev - 1)
    assert chain.mem.resolve_support("u", [chain.trip], known_rev=rev)[chain.trip].current
    chain.mem.close()


def test_timeout_waiting_for_writer(tmp_path):
    """在其他连接占用写槽时超时，解除阻塞后不能再调用。"""
    path = tmp_path / "d"
    mem = sp.world(path)
    other = memory(path)
    adapter = sp.fixed(sp.VALID, 0)
    register(adapter)
    task = sp.task_for(mem)
    other.store.db.execute("BEGIN IMMEDIATE")
    result = shadow.replay(mem.store, task, timeout_s=0.03)
    other.store.db.rollback()
    with mem.store.lock:
        assert result["action"] == "discard"
        assert not adapter.calls
        assert not shadow.shadow_records(mem.store.db, "u")
    other.close()
    mem.close()
