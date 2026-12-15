"""库内证据复查开关的接线: 候选阶段的一次补查, 合并结果过闸门后进入装包.

02 的触发与合并是它自己的算法 (见 tests/test_internal_recheck.py); 这里只验证接线:
首轮候选的装配 (版本、条款键、05 的状态标志)、补查证据再过一遍有效性闸门、开关关闭
时行为不变、历史回看读不到之后的更正。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dmsa.memory import CodingMemory
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.ranking import QueryFeatures
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_recheck import merge_fact_hits, recheck_stage
from tests.support_state_support import add, bodies, client, http_find
from tests.test_search_view_consistency import moved

OLD = "国内出差，住宿上限为500元，后续以修订通知为准。"
NEW = "从2025年起，国内出差住宿上限改为600元。"
PLAIN_OLD = "国内出差，住宿上限为500元。"
OLD_FIRST = "500元的住宿上限还有效吗？"
LOG = "The team keeps a log."
NO_FEATURES = QueryFeatures(frozenset(), frozenset(), frozenset())


def limits(path: Path, **switches: int) -> CodingMemory:
    """旧标准带修订提示, 之后写入更正."""
    mem = CodingMemory(path, policy=SearchPolicy(**switches))
    add(mem, "old", OLD)
    add(mem, "new", NEW)
    return mem


def served(mem: CodingMemory, query: str, top_k: int = 5) -> list[str]:
    """返回检索到的正文 (去掉来源头)."""
    return [hit.content.split("]\n", 1)[1].rstrip("。") for hit in mem.search(query, "u", top_k)]


def chunk_of(mem: CodingMemory, request: str) -> str:
    """返回承载某条请求消息的切片 ID."""
    row = mem.store.db.execute(
        "SELECT c.id FROM chunks c JOIN messages m ON m.id=c.message_id "
        "JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id "
        "WHERE c.user_id='u' AND r.request_id=?",
        (request,),
    ).fetchone()
    return str(row[0])


def test_switch_off_keeps_both_versions(tmp_path: Path) -> None:
    """回退: 开关关闭时沿用原路径 —— 旧标准与新标准一起交付, 旧标准还可能排在前面."""
    mem = limits(tmp_path / "a")

    assert served(mem, OLD_FIRST) == [OLD.rstrip("。"), NEW.rstrip("。")]
    mem.close()


def test_corrected_old_rule_makes_way_for_the_correction(tmp_path: Path) -> None:
    """正常路径: 首轮带出旧标准, 一次补查找回库里的更正; 旧标准让位, 同一句不重复交付."""
    for switches in (
        {"recheck": 1},
        {"recheck": 1, "support_state": 1},
        {"recheck": 1, "scope_revision": 1},
    ):
        mem = limits(tmp_path / "".join(sorted(switches)), **switches)

        assert served(mem, OLD_FIRST) == [NEW.rstrip("。")]
        assert served(mem, "国内出差住宿上限是多少？") == [NEW.rstrip("。")]
        mem.close()


def test_history_lookup_does_not_see_later_corrections(tmp_path: Path) -> None:
    """边界: 回看更正写入之前的版本, 补查读不到之后的更正, 旧标准照常交付."""
    http = client(limits(tmp_path / "a", recheck=1))

    assert http_find(http, OLD_FIRST, known_at_revision=1) == [OLD]
    assert http_find(http, OLD_FIRST, known_at_revision=2) == [NEW]


def stage(
    mem: CodingMemory, query: str, ranked: dict[str, float], policy: SearchPolicy
) -> Any:
    """按主流程的口径跑一次补查阶段: 闸门结果原样传给它."""
    gate = policy_gate(mem.store.db, "u", list(ranked), policy=policy)
    return recheck_stage(
        mem.store,
        "u",
        query,
        ranked,
        NO_FEATURES,
        gate,
        policy=policy,
        valid_at=None,
        known_rev=None,
        top_k=5,
    )


def test_stage_flags_a_trimmed_chunk_and_bring_back_the_current_value(tmp_path: Path) -> None:
    """正常路径: 被收窄的切片带 superseded 标志触发补查; 补查带回的现行值照常交付.

    首轮只有一条切片, 巴黎那行已被柏林取代。补查找回同一条键下的事实 (柏林) 作为
    事实层证据; 单行的巴黎切片 02 自己按事实账本抑制。
    """
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(support_state=1, recheck=1))
    add(mem, "paris-log", f"Alice lives in Paris.\n{LOG}")
    moved(mem)
    log = chunk_of(mem, "paris-log")

    outcome = stage(mem, "team log", {log: 1.0}, mem.policy)

    assert outcome.report is not None
    assert outcome.report.decision.signals == ("obsolete_evidence",)
    assert outcome.report.stop_reason == "evidence_added"
    assert [hit.content for _, hit in outcome.extra_hits] == [
        f"[source={mid_of(mem, 'move')}] Alice moved to Berlin."
    ]
    delivered = bodies(mem.search("team log", "u", 5))
    assert LOG in delivered[0]
    assert all("Paris" not in text for text in delivered)
    assert any("Berlin" in text for text in delivered)
    mem.close()


def test_extra_that_fails_the_validity_gate_stays_out(tmp_path: Path) -> None:
    """正常路径: 补查来的证据再过一遍闸门 —— 02 放行、05 判为不作现状的切片不进入候选.

    政策已被取消, 它的商务舱条款不再作现状 (05 的主体状态规则); 02 的账本只看事实
    状态, 会把这条条款作为补查结果带回。
    """
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(support_state=1, recheck=1))
    add(mem, "economy", "The employee policy allows economy class.\nNotes are kept.")
    add(mem, "business", "The employee policy allows business class.")
    add(mem, "cancel", "The employee policy was cancelled last week.")
    economy, business = chunk_of(mem, "economy"), chunk_of(mem, "business")

    outcome = stage(mem, "economy class notes", {economy: 1.0}, mem.policy)

    assert outcome.report is not None
    assert outcome.report.decision.signals == ("obsolete_evidence",)
    assert business in outcome.report.merge.added_ids
    assert business not in outcome.ranks
    assert outcome.extra_hits == ()
    delivered = [hit.content for hit in mem.search("economy class notes", "u", 5)]
    assert delivered
    assert all("business class" not in text for text in delivered)
    mem.close()


def mid_of(mem: CodingMemory, request: str) -> str:
    """返回某条请求对应消息的 ID."""
    row = mem.store.db.execute(
        "SELECT m.id FROM messages m JOIN requests r ON r.user_id=m.user_id "
        "AND r.request_id=m.request_id WHERE m.user_id='u' AND r.request_id=?",
        (request,),
    ).fetchone()
    return str(row[0])


def test_stage_without_candidates_leaves_everything(tmp_path: Path) -> None:
    """边界: 首轮没有候选时不做补查, 原样返回."""
    mem = limits(tmp_path / "a", recheck=1)
    outcome = recheck_stage(
        mem.store,
        "u",
        OLD_FIRST,
        {},
        NO_FEATURES,
        GateResult(),
        policy=mem.policy,
        valid_at=None,
        known_rev=None,
        top_k=5,
    )

    assert (outcome.ranks, outcome.extra_hits, outcome.report) == ({}, (), None)
    mem.close()


def test_merge_fact_hits_keeps_count_and_budget() -> None:
    """边界: 事实层证据插入时装包条数不超过 top_k; 追加的证据放不进字符预算就不再追加."""
    packed = [SearchHit(str(index), f"[request={index}]\nline {index}", 1.0) for index in range(3)]
    correction = ("correction", SearchHit("c", "[source=c] corrected", 1.0))
    appended = ("appended", SearchHit("a", "[source=a] appended", 1.0))

    merged = merge_fact_hits(list(packed), [correction, appended], 3, 0)
    assert [hit.id for hit in merged] == ["c", "0", "1"]
    used = len("".join(hit.content for hit in packed))
    tight = merge_fact_hits(list(packed), [correction, appended], 5, used + 5)
    assert [hit.id for hit in tight] == ["c", "0", "1", "2"]
    assert merge_fact_hits(list(packed), [], 3, 0) == packed


def test_candidates_carry_revision_and_flags(tmp_path: Path) -> None:
    """正常路径: 复查候选的写入版本取自切片; 被收窄的切片带 superseded 标志."""
    from dmsa.memory.kernel.support_recheck import _candidates

    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(support_state=1))
    add(mem, "paris-log", f"Alice lives in Paris.\n{LOG}")
    add(mem, "later", "The cafeteria opens at nine.")
    first = chunk_of(mem, "paris-log")
    second = chunk_of(mem, "later")
    gate = GateResult(rewrites={first: (0, 1, LOG)})

    candidates, texts = _candidates(
        mem.store.db, "u", [first, second], {first: 2.0, second: 1.0}, gate
    )

    assert [item.source_id for item in candidates] == [first, second]
    assert [item.revision for item in candidates] == [1, 2]
    assert (candidates[0].superseded, candidates[1].superseded) == (True, False)
    assert candidates[0].clause == "alice|home"
    assert texts[first].startswith("Alice lives in Paris.")
    mem.close()


def test_http_entry_runs_the_recheck_too(tmp_path: Path) -> None:
    """正常路径: HTTP 入口走同一条检索主流程, 补查同样生效."""
    http = client(limits(tmp_path / "a", recheck=1))

    assert http_find(http, OLD_FIRST) == [NEW]


def test_english_move_is_left_to_the_support_rules(tmp_path: Path) -> None:
    """边界: 02 的更正判定要双方都有数值 —— 没有数值的搬迁交给 05 的规则, 02 不越界."""
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(recheck=1))
    moved(mem)

    assert sorted(served(mem, "What is the current city of residence of Alice?")) == sorted(
        ["Alice lives in Paris.", "Alice moved to Berlin."]
    )
    mem.close()
