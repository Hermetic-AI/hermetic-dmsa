"""观测层时间回放一致性测试（方案 §2.1: 纠错不得改写历史回看）.

事实通道的修复已覆盖 ``fact_status_events``; 本文件把同一验收口径延伸到观测层:
撤销后再恢复, 撤销前版本的 as-of 查询不得改写; 每一步保存的查询快照与最终
重放完全一致.
"""

from __future__ import annotations

from pathlib import Path

from dmsa.memory import AsOf, CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.observation_events import (
    ACTOR_BACKFILL,
    ACTOR_EXPLICIT,
    backfill_events_from_status,
    event_history,
    observation_state_at,
)
from dmsa.memory.kernel.observation_lifecycle import (
    STATE_ACTIVE,
    STATE_REVOKED,
    cond_key,
    observation_event_history,
    repromote_observation,
    revoke_observation,
)
from dmsa.memory.kernel.observations import condition_notes, parse_observations

PASS_LINE = "metric=price cache=off expected=100 actual=100"
FAIL_LINE = "metric=price cache=on expected=100 actual=120"
FIX_LINE = "metric=price cache=on expected=100 actual=100"


def notes_at(mem: CodingMemory, revision: int | None):
    """按版本回看条件观测笔记."""
    seeds = {r["id"]: 1.0 for r in mem.store.rows("u")}
    as_of = AsOf(revision=revision) if revision is not None else None
    return condition_notes(mem.store, "u", seeds, as_of, 1.0)


def status_row(mem: CodingMemory, quote: str):
    """取一条观测的当前状态行."""
    return mem.store.db.execute(
        "SELECT mid, quote FROM observation_status WHERE user_id='u' AND quote=?", (quote,)
    ).fetchone()


def key_of(line: str) -> tuple[str, str]:
    """取观测键 (metric, 条件键)."""
    obs = parse_observations(line)[0]
    return obs.metric, cond_key(obs.conditions)


def test_supersede_then_repromote_keeps_revision_two_view(tmp_path: Path) -> None:
    """正常路径: rev2 自动撤销 FAIL、rev3 恢复后, 回看 rev2 仍无 FAIL 笔记."""
    mem = CodingMemory(tmp_path / "obs.sqlite", policy=SearchPolicy(observation_weight=1))
    snapshots: dict[int | None, dict[str, str]] = {}
    mem.add("r1", "u", "s", [SourceMessage("tool", PASS_LINE), SourceMessage("tool", FAIL_LINE)])
    snapshots[1] = notes_at(mem, 1)
    assert snapshots[1]
    mem.add("r2", "u", "s", [SourceMessage("tool", FIX_LINE)])
    snapshots[2] = notes_at(mem, 2)
    assert snapshots[2] == {}  # FAIL 被 rev2 自动归位撤销, 无对照笔记
    metric, key = key_of(FAIL_LINE)
    row = status_row(mem, FAIL_LINE)
    repromote_observation(
        mem.store.db, "u", "s", row["mid"], row["quote"], metric, key,
        decided_by="r3", revision=3,
    )
    snapshots[3] = notes_at(mem, None)
    # rev3 恢复后 cache=on 同时存在通过与失败判定, 笔记层按设计跳过混合判定条件组;
    # 语义由事件回放断言承担.
    replayed = {rev: notes_at(mem, rev) for rev in (1, 2, 3)}
    assert replayed[1] == snapshots[1]
    assert replayed[2] == snapshots[2] == {}
    assert replayed[3] == snapshots[3]
    # rev2 口径下 FAIL 已被 rev2 的自动归位撤销: 事件回放不受 rev3 纠错影响.
    assert observation_state_at(
        mem.store.db, "u", "s", row["mid"], row["quote"], metric, key, 2
    ) == STATE_REVOKED
    assert observation_state_at(
        mem.store.db, "u", "s", row["mid"], row["quote"], metric, key, 3
    ) == STATE_ACTIVE
    events = event_history(mem.store.db, "u", "s", metric, key)
    assert [str(e["actor_kind"]) for e in events] == ["system", ACTOR_EXPLICIT]
    assert [str(e["state"]) for e in events] == [STATE_REVOKED, STATE_ACTIVE]
    mem.close()


def test_explicit_revoke_and_repromote_keeps_past_revision_empty(tmp_path: Path) -> None:
    """正常路径: rev5 显式撤销使 rev5 为空, rev6 恢复后回看 rev5 仍为空."""
    mem = CodingMemory(tmp_path / "obs.sqlite", policy=SearchPolicy(observation_weight=1))
    mem.add("r1", "u", "s", [SourceMessage("tool", PASS_LINE), SourceMessage("tool", FAIL_LINE)])
    assert notes_at(mem, None)
    metric, key = key_of(FAIL_LINE)
    row = status_row(mem, FAIL_LINE)
    revoke_observation(
        mem.store.db, "u", "s", row["mid"], row["quote"], metric, key,
        decided_by="manual", revision=5,
    )
    assert notes_at(mem, 5) == {}
    repromote_observation(
        mem.store.db, "u", "s", row["mid"], row["quote"], metric, key,
        decided_by="manual", revision=6,
    )
    assert notes_at(mem, 5) == {}
    assert notes_at(mem, 6)
    assert notes_at(mem, 1)
    mem.close()


def test_observation_backfill_is_idempotent(tmp_path: Path) -> None:
    """边界条件: 旧库观测回填幂等; backfill 只证明自该版本起状态如此."""
    mem = CodingMemory(tmp_path / "obs.sqlite", policy=SearchPolicy(observation_weight=1))
    mem.add("r1", "u", "s", [SourceMessage("tool", PASS_LINE), SourceMessage("tool", FAIL_LINE)])
    metric, key = key_of(FAIL_LINE)
    row = status_row(mem, FAIL_LINE)
    assert backfill_events_from_status(mem.store.db) == 2  # PASS 与 FAIL 各回填一条
    assert backfill_events_from_status(mem.store.db) == 0
    events = observation_event_history(mem.store.db, "u", "s", metric, key)
    assert len(events) == 1
    assert str(events[0]["actor_kind"]) == ACTOR_BACKFILL
    assert observation_state_at(
        mem.store.db, "u", "s", row["mid"], row["quote"], metric, key, 9
    ) == STATE_ACTIVE
    mem.close()
