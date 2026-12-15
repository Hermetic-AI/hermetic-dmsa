"""1214 五个方向的分项开关: 默认关闭、环境变量读入、显式策略优先、状态上报与回退."""

from __future__ import annotations

import importlib
from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.errors import DMSAError, InvalidConfigValueError
from dmsa.memory import (
    CodingMemory,
    CodingMemoryValidationError,
    FeatureFlags,
    SearchPolicy,
    load_features,
    load_policy,
    with_features,
)
from dmsa.memory.kernel.features import FEATURE_ENV, FEATURE_MODULES, FEATURES, feature_levels
from tests.support_state_support import add, client, find
from tests.test_search_view_consistency import BERLIN, GENERAL_QUESTION, PARIS, moved


def test_all_switches_default_to_off_and_are_bounded() -> None:
    """正常 / 异常路径: 默认全关; 档位只接受 0 到 2 的整数."""
    assert feature_levels(SearchPolicy()) == dict.fromkeys(FEATURES, 0)
    assert feature_levels(SearchPolicy(support_state=2))["support_state"] == 2
    for bad in (3, -1, 1.0, "1"):
        with pytest.raises(CodingMemoryValidationError):
            SearchPolicy(recheck=bad)  # type: ignore[arg-type]


def test_levels_are_read_from_environment() -> None:
    """正常路径与边界: 环境变量的真值 / 假值写法与整数档位; 不认识的取值报配置错误."""
    environ = {
        FEATURE_ENV["scope_revision"]: "1",
        FEATURE_ENV["support_state"]: "TRUE",
        FEATURE_ENV["recheck"]: "on",
        FEATURE_ENV["evidence_sets"]: "2",
        FEATURE_ENV["source_span"]: "off",
    }
    assert load_features(environ).to_dict() == {
        "scope_revision": 1,
        "support_state": 1,
        "recheck": 1,
        "evidence_sets": 2,
        "source_span": 0,
    }
    assert load_features({}).active() == ()
    assert load_features({FEATURE_ENV["support_state"]: "no"}).support_state == 0
    with pytest.raises(InvalidConfigValueError):
        load_features({FEATURE_ENV["recheck"]: "3"})
    with pytest.raises(InvalidConfigValueError):
        load_features({FEATURE_ENV["recheck"]: "maybe"})
    assert issubclass(InvalidConfigValueError, DMSAError)


def test_explicit_policy_wins_over_environment(tmp_path: Path) -> None:
    """边界: 调用方显式给了策略就按它执行; 只有没给策略时才读环境变量."""
    environ = {FEATURE_ENV["support_state"]: "1"}
    base = SearchPolicy(dense_weight=0.0)
    loaded = load_policy(base, environ)

    assert (loaded.support_state, loaded.dense_weight) == (1, 0.0)
    assert base.support_state == 0
    explicit = CodingMemory(tmp_path / "explicit", policy=base)
    assert explicit.policy.support_state == 0
    explicit.close()


def test_instance_without_policy_reads_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常路径: 没有收到策略的实例经共享工厂取默认策略, 开关与环境变量一致."""
    for variable in FEATURE_ENV.values():
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv(FEATURE_ENV["support_state"], "1")
    monkeypatch.setenv(FEATURE_ENV["recheck"], "true")
    mem = CodingMemory(tmp_path / "implicit")

    assert feature_levels(mem.policy) == {
        "scope_revision": 0,
        "support_state": 1,
        "recheck": 1,
        "evidence_sets": 0,
        "source_span": 0,
    }
    mem.close()


def test_with_features_copies_only_the_switches() -> None:
    """正常路径: 沿用另一份策略的分项开关, 其余检索参数保持不变."""
    source = SearchPolicy(support_state=1, recheck=2, dense_weight=0.0)
    target = with_features(SearchPolicy(dense_weight=0.5, candidate_limit=7), source)

    assert (target.support_state, target.recheck) == (1, 2)
    assert (target.dense_weight, target.candidate_limit) == (0.5, 7)
    assert FeatureFlags(support_state=1).active() == ("support_state",)
    assert replace(source, support_state=0).support_state == 0


def test_status_reports_the_levels_in_effect(tmp_path: Path) -> None:
    """正常路径: HTTP 状态接口上报产品实例实测到的开关档位."""
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(support_state=1))
    with client(mem) as http:
        reported = http.get("/status").json()["features"]

    assert reported["support_state"] == 1
    assert reported["recheck"] == 0


def test_every_direction_has_an_importable_module() -> None:
    """边界: 五个方向的模块路径都能导入 (评测端按同一份映射判定实验组可用)."""
    for name, module in FEATURE_MODULES.items():
        assert importlib.import_module(module) is not None, name
    assert set(FEATURE_MODULES) == set(FEATURES) == set(FEATURE_ENV)


def test_switch_off_restores_stale_delivery(tmp_path: Path) -> None:
    """回退: 环境变量撤掉后重新打开的库回到原路径 —— 过期事实照旧交付."""
    path = tmp_path / "a"
    on = CodingMemory(path, policy=load_policy(environ={FEATURE_ENV["support_state"]: "1"}))
    moved(on)
    assert all(PARIS not in text for text in find(on, GENERAL_QUESTION))
    on.close()

    off = CodingMemory(path, policy=load_policy(environ={}))

    assert off.policy.support_state == 0
    assert find(off, GENERAL_QUESTION)[:2] == [PARIS, BERLIN]
    off.close()


def test_deleting_a_scope_on_a_fresh_database_is_idempotent(tmp_path: Path) -> None:
    """回归: 全新的库 (尚未写入任何内容) 删作用域不应报错, 删空是幂等操作."""
    mem = CodingMemory(tmp_path / "a")

    mem.delete_scope("nobody")
    add(mem, "note", "The cafeteria is closed on Fridays.")
    mem.delete_scope("u")
    mem.delete_scope("u")

    assert find(mem, "cafeteria") == []
    mem.close()


def test_deleting_a_scope_clears_every_scope_table(tmp_path: Path) -> None:
    """回归: 清理作用域后不留任何按作用域分列的账 —— 事实状态事件、观测状态、合并与迁移记录一并清掉.

    同一请求重新写入会得到同样的消息 ID; 旧的事件若留下来, 会套到新事实上。
    """
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(support_state=1))
    add(mem, "paris", "Alice lives in Paris.")
    add(mem, "move", "Alice moved to Berlin.")
    add(mem, "old", "The old note stays revoked.", user="v")
    db = mem.store.db
    tables = [
        str(row[0])
        for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if row[0] in SCOPE_TABLES
    ]
    assert {"fact_status_events", "support_groups", "support_decisions"} <= set(tables)
    mem.delete_scope("u")

    for table in tables:
        left = db.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id='u'").fetchone()[0]
        assert left == 0, table
    assert db.execute("SELECT COUNT(*) FROM messages WHERE user_id='v'").fetchone()[0] == 1
    add(mem, "paris-again", "Alice lives in Paris.")
    assert find(mem, "Where does Alice live?") == [PARIS]
    mem.close()


SCOPE_TABLES = (
    "temporal_facts",
    "fact_status",
    "fact_status_events",
    "fact_support",
    "observation_sources",
    "observation_status",
    "observation_status_events",
    "memory_consolidations",
    "memory_transfers",
    "rule_verification",
    "scope_claims",
    "scope_overrides",
    "support_groups",
    "support_members",
    "support_decisions",
    "support_current",
    "support_progress",
    "support_status",
    "messages",
    "chunks",
)
