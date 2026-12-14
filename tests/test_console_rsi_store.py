"""RSI 审计表只读基础设施的边界与异常测试。"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.services import rsi_store
from dmsa.errors import ConsoleError
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.inspect.memory_browser_data import _connect_readonly
from dmsa.memory import SearchPolicy
from tests.console_rsi_support import SCOPE, activate_version, seed_rsi, store_version
from tests.console_support import build_store

OTHER_SCOPE = "repo-b"


def _seeded(tmp_path: Path) -> Path:
    """建库并写入闭环表、轨迹、标签与一条审计事件。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    return database


def _bare(tmp_path: Path) -> Path:
    """建一个没有闭环表的旧库。"""
    return build_store(tmp_path / "legacy.sqlite")


@pytest.mark.parametrize("bad", ["", "   ", None, 7])
def test_require_scope_rejects_blank_and_non_text(bad: Any) -> None:
    """空白与非文本 scope 一律报错，不回退到全库。"""
    with pytest.raises(ConsoleError):
        rsi_store.require_scope(bad)


def test_require_scope_keeps_the_given_key() -> None:
    """合法 scope 原样返回，拆分分区键由调用方负责。"""
    assert rsi_store.require_scope(SCOPE) == SCOPE


@pytest.mark.parametrize("bad", [0, -1, True, False, 1.5, "5", None])
def test_bounded_limit_rejects_invalid_values(bad: Any) -> None:
    """布尔、浮点、字符串与非正数都不是合法上限。"""
    with pytest.raises(ConsoleError):
        rsi_store.bounded_limit(bad)


def test_bounded_limit_clamps_to_max() -> None:
    """上限收敛到 1..MAX_LIMIT。"""
    assert rsi_store.bounded_limit(1) == 1
    assert rsi_store.bounded_limit(rsi_store.MAX_LIMIT) == rsi_store.MAX_LIMIT
    assert rsi_store.bounded_limit(rsi_store.MAX_LIMIT + 500) == rsi_store.MAX_LIMIT


@pytest.mark.parametrize("value", [None, "", "{", "{}", '{"a": 1}', '"text"', "3"])
def test_parse_ids_returns_empty_for_invalid_payloads(value: Any) -> None:
    """非法 JSON、非数组与空值一律按空列表处理。"""
    assert rsi_store.parse_ids(value) == []


def test_parse_ids_stringifies_items() -> None:
    """数组元素统一转成字符串，保证 ID 可比对。"""
    assert rsi_store.parse_ids('["a", 1, null]') == ["a", "1", "None"]


@pytest.mark.parametrize("value", [None, "", "[]", "text", "{"])
def test_parse_object_returns_empty_for_invalid_payloads(value: Any) -> None:
    """非法 JSON 与非对象一律按空字典处理。"""
    assert rsi_store.parse_object(value) == {}


def test_parse_object_keeps_mapping() -> None:
    """合法对象原样解析。"""
    assert rsi_store.parse_object('{"neighbor_window": 2}') == {"neighbor_window": 2}


def test_tables_lists_existing_tables(tmp_path: Path) -> None:
    """表名集合同时包含记忆表与闭环表。"""
    with closing(_connect_readonly(_seeded(tmp_path))) as db:
        present = rsi_store.tables(db)

    assert {"chunks", "rsi_traces", "rsi_feedback", "rsi_events"} <= present


def test_rows_returns_empty_for_missing_table(tmp_path: Path) -> None:
    """表不存在时返回空列表，而不是抛 SQL 错误。"""
    with closing(_connect_readonly(_seeded(tmp_path))) as db:
        present = rsi_store.tables(db)

        assert rsi_store.rows(db, present, "not_a_table", "SELECT 1", ()) == []


def test_rows_maps_columns_to_dict(tmp_path: Path) -> None:
    """查询结果按列名转成字典。"""
    with closing(_connect_readonly(_seeded(tmp_path))) as db:
        present = rsi_store.tables(db)
        found = rsi_store.rows(
            db, present, "rsi_events", "SELECT id, kind FROM rsi_events ORDER BY id", ()
        )

    assert found == [{"id": 1, "kind": "seed"}]


def test_policy_state_uses_supplied_default(tmp_path: Path) -> None:
    """未激活策略时回显调用方给出的默认策略。"""
    body = rsi_store.policy_state(_seeded(tmp_path), SCOPE, SearchPolicy(neighbor_window=3))

    assert body["source"] == "memory_default"
    assert body["available"] is True
    assert body["policy"]["neighbor_window"] == 3
    assert body["version"]
    assert body["fields"] == sorted(body["policy"])


def test_policy_state_reports_active_version(tmp_path: Path) -> None:
    """已激活版本时来源是 active，并回显存储的策略体。"""
    database = _seeded(tmp_path)
    activate_version(database, SCOPE, "v-active", {"neighbor_window": 5})

    body = rsi_store.policy_state(database, SCOPE)

    assert body["source"] == "active"
    assert body["version"] == "v-active"
    assert body["policy"] == {"neighbor_window": 5}


def test_policy_state_marks_unavailable_without_tables(tmp_path: Path) -> None:
    """没有闭环表的旧库如实标记不可用。"""
    body = rsi_store.policy_state(_bare(tmp_path), SCOPE)

    assert body["available"] is False
    assert body["source"] == "memory_default"


def test_policy_state_requires_scope(tmp_path: Path) -> None:
    """空白 scope 报错。"""
    with pytest.raises(ConsoleError):
        rsi_store.policy_state(_seeded(tmp_path), "  ")


def test_versions_filter_by_scope_and_mark_active(tmp_path: Path) -> None:
    """按 scope 过滤版本，并标记当前激活的那个。"""
    database = _seeded(tmp_path)
    store_version(database, SCOPE, "v-1", {"neighbor_window": 2})
    store_version(database, OTHER_SCOPE, "v-2", {"neighbor_window": 4})
    activate_version(database, SCOPE, "v-1", {"neighbor_window": 2})

    body = rsi_store.versions(database, SCOPE)

    assert body["available"] is True
    assert [item["version"] for item in body["items"]] == ["v-1"]
    assert body["items"][0]["active"] is True
    assert body["items"][0]["policy"] == {"neighbor_window": 2}


def test_versions_list_every_scope_when_scope_empty(tmp_path: Path) -> None:
    """空 scope 列出全部 scope 的版本，未激活的标记为 false。"""
    database = _seeded(tmp_path)
    store_version(database, SCOPE, "v-1", {"neighbor_window": 2})
    store_version(database, OTHER_SCOPE, "v-2", {"neighbor_window": 4})
    activate_version(database, SCOPE, "v-1", {"neighbor_window": 2})

    body = rsi_store.versions(database)

    assert body["scope"] == ""
    assert body["total"] == 2
    assert {item["scope"]: item["active"] for item in body["items"]} == {
        SCOPE: True,
        OTHER_SCOPE: False,
    }


def test_versions_degrade_without_table(tmp_path: Path) -> None:
    """没有版本表时返回空列表与 available=false。"""
    body = rsi_store.versions(_bare(tmp_path), SCOPE)

    assert body["available"] is False
    assert body["items"] == []
    assert body["total"] == 0


def test_versions_reject_non_positive_limit(tmp_path: Path) -> None:
    """非法上限报错。"""
    with pytest.raises(ConsoleError):
        rsi_store.versions(_seeded(tmp_path), SCOPE, 0)


def test_active_filters_by_scope(tmp_path: Path) -> None:
    """按 scope 只返回该 scope 的活动版本。"""
    database = _seeded(tmp_path)
    activate_version(database, SCOPE, "v-1", {"neighbor_window": 2})
    activate_version(database, OTHER_SCOPE, "v-2", {"neighbor_window": 4})

    body = rsi_store.active(database, SCOPE)

    assert body["available"] is True
    assert body["items"] == [{"scope": SCOPE, "version": "v-1", "policy": {"neighbor_window": 2}}]


def test_active_lists_every_scope_when_scope_empty(tmp_path: Path) -> None:
    """空 scope 列出全部活动版本。"""
    database = _seeded(tmp_path)
    activate_version(database, SCOPE, "v-1", {"neighbor_window": 2})
    activate_version(database, OTHER_SCOPE, "v-2", {"neighbor_window": 4})

    body = rsi_store.active(database)

    assert body["scope"] == ""
    assert {item["scope"] for item in body["items"]} == {SCOPE, OTHER_SCOPE}
    assert body["total"] == 2


def test_active_degrades_without_tables(tmp_path: Path) -> None:
    """没有活动表时返回空列表与 available=false。"""
    body = rsi_store.active(_bare(tmp_path), SCOPE)

    assert body["available"] is False
    assert body["items"] == []


def test_events_filter_by_scope_and_limit(tmp_path: Path) -> None:
    """按 scope 过滤事件，limit 生效且 payload 已解析。"""
    database = _seeded(tmp_path)
    store = RetrievalFeedbackStore(database)
    try:
        store.event(OTHER_SCOPE, "other_seed", {"seeded": False})
    finally:
        store.close()

    scoped = rsi_store.events(database, SCOPE)
    everything = rsi_store.events(database, "", 1)

    assert [item["kind"] for item in scoped["items"]] == ["seed"]
    assert scoped["items"][0]["payload"] == {"seeded": True}
    assert scoped["items"][0]["scope"] == SCOPE
    assert scoped["items"][0]["created_at"]
    assert everything["total"] == 1
    assert everything["items"][0]["kind"] == "other_seed"


def test_events_degrade_without_table(tmp_path: Path) -> None:
    """没有事件表时返回空列表与 available=false。"""
    body = rsi_store.events(_bare(tmp_path), SCOPE)

    assert body["available"] is False
    assert body["items"] == []


def test_events_reject_non_positive_limit(tmp_path: Path) -> None:
    """非法上限报错。"""
    with pytest.raises(ConsoleError):
        rsi_store.events(_seeded(tmp_path), SCOPE, 0)
