"""原文行的条款与状态文法, 以及闸门的行级交付 (收窄子区间 / 就地占位 / 引用行依附结论)."""

from __future__ import annotations

import re
from pathlib import Path

from dmsa.memory import CodingMemory
from dmsa.memory.kernel.support_gate import gate_chunks
from dmsa.memory.kernel.support_rules import (
    STATUS_RESTORED,
    STATUS_REVOKED,
    is_prose,
    line_offsets,
    provision,
    status_statement,
)
from tests.support_state_support import (
    CANCELLATION,
    CONCLUSION,
    POLICY,
    REINSTATEMENT,
    TRIP,
    add,
    body,
    memory,
    node_for,
)

RANGE = re.compile(r"chars=(\d+):(\d+)")


def test_status_statements_are_recognized_in_both_languages() -> None:
    """正常路径: 取消与恢复两类状态行都能识别出主体、动作与生效日."""
    def action(text: str) -> str:
        found = status_statement(text)
        assert found is not None, text
        return found.action

    cancelled = status_statement("The employee policy was cancelled last week.")
    assert cancelled is not None
    assert (cancelled.subject, cancelled.action, cancelled.effective) == (
        "employee policy",
        STATUS_REVOKED,
        "",
    )
    for text in (
        "The contract expired.",
        "That rule no longer applies.",
        "员工政策已取消",
        "差旅政策被撤销了",
        "合同已作废。",
        "规定自2025-05-01起失效",
    ):
        assert action(text) == STATUS_REVOKED, text
    for text in (
        "The employee policy was reinstated this morning.",
        "The policy is back in effect.",
        "员工政策已恢复",
        "合同已续期",
    ):
        assert action(text) == STATUS_RESTORED, text
    dated = status_statement("The travel budget was suspended on 2025-05-01.")
    dated_zh = status_statement("规定自2025-05-01起失效")
    assert dated is not None
    assert dated.effective == "2025-05-01"
    assert dated_zh is not None
    assert dated_zh.effective == "2025-05-01"


def test_status_statements_ignore_hearsay_negation_and_questions() -> None:
    """异常路径: 否定、假设、疑问、传闻、带宾语的及物句都不是状态行."""
    for text in (
        "The policy was not cancelled.",
        "If the policy was cancelled, book economy.",
        "Was the policy cancelled?",
        "I was told the trip is cancelled.",
        "我取消了会议",
        "因为政策取消了，所以只能订经济舱。",
        POLICY,
        "The meeting starts at nine.",
    ):
        assert status_statement(text) is None, text


def test_provisions_are_recognized_by_subject() -> None:
    """正常路径: 条款行返回它的主体 (冠词与指示词不计), 中文同样适用."""
    assert provision(POLICY) == "employee policy"
    assert provision("Business class needs the trip to be approved.") == "business class"
    assert provision("This policy covers overseas travel.") == "policy"
    assert provision("- The Berlin office allows dogs.") == "berlin office"
    assert provision("差旅政策规定经济舱") == "差旅政策"
    assert provision("员工政策允许高级员工乘坐商务舱") == "员工政策"
    plain = [
        TRIP,
        "I like drinking coffee on weekdays.",
        "Alice lives in Paris.",
        "我喜欢在工作日喝咖啡",
    ]
    for text in plain:
        assert provision(text) is None, text
    assert is_prose(POLICY)
    assert is_prose("- The Berlin office allows dogs.")
    assert not is_prose("def total(): return 4")
    assert not is_prose("x = policy.allowance")
    assert not is_prose("# The policy allows business class")


def test_line_offsets_exclude_line_breaks() -> None:
    """边界: 行区间不含行尾换行, 空行与 Windows 换行都按行切开."""
    assert line_offsets("One.\r\n\r\n  Two.  \n") == [(0, 4, "One."), (6, 6, ""), (8, 16, "Two.")]


def chunks(mem: CodingMemory, request: str) -> list[str]:
    """返回某条请求的切片 ID."""
    rows = mem.store.db.execute(
        "SELECT id FROM chunks WHERE user_id='u' AND request_id=?", (request,)
    )
    return [str(row[0]) for row in rows]


def test_gate_drops_whole_chunk_when_every_line_is_stale(tmp_path: Path) -> None:
    """正常路径: 切片里每一行都不是现状时整条不交付; 取消之前不拦."""
    mem = memory(tmp_path / "a")
    add(mem, "policy", POLICY)
    chunk = chunks(mem, "policy")[0]

    assert gate_chunks(mem.store.db, "u", [chunk]).dropped == frozenset()
    add(mem, "cancel", CANCELLATION)
    result = gate_chunks(mem.store.db, "u", [chunk])

    assert result.dropped == frozenset({chunk})
    assert result.checked == 1
    mem.close()


def test_gate_narrows_to_kept_lines_and_keeps_them_verbatim(tmp_path: Path) -> None:
    """正常路径: 过期行在头部或尾部时收窄为剩余行的子区间, 新正文逐字来自原正文."""
    mem = memory(tmp_path / "a")
    add(mem, "alice", "Alice lives in Paris.\nBob lives in Lisbon.\nI work remotely.")
    add(mem, "paris", "Alice lives in Paris.\nI like tea.")
    add(mem, "move", "Alice moved to Berlin.")
    head, tail = chunks(mem, "alice")[0], chunks(mem, "paris")[0]

    result = gate_chunks(mem.store.db, "u", [head, tail])

    assert head in result.rewrites
    assert tail in result.rewrites
    offset, _, narrowed = result.rewrites[head]
    text = str(mem.store.db.execute("SELECT text FROM chunks WHERE id=?", (head,)).fetchone()[0])
    assert narrowed == text[offset:] == "Bob lives in Lisbon.\nI work remotely."
    _, _, kept = result.rewrites[tail]
    assert kept == "I like tea."
    assert "Paris" not in narrowed + kept
    mem.close()


def test_gate_leaves_a_note_when_stale_line_is_in_the_middle(tmp_path: Path) -> None:
    """边界: 过期行夹在中间时就地留一句不含原话的说明, 其余行逐字保留."""
    mem = memory(tmp_path / "a")
    add(mem, "alice", "I like tea.\nAlice lives in Paris.\nI work remotely.")
    chunk = chunks(mem, "alice")[0]
    assert gate_chunks(mem.store.db, "u", [chunk]).rewrites == {}

    add(mem, "move", "Alice moved to Berlin.")
    result = gate_chunks(mem.store.db, "u", [chunk])

    _, _, rewritten = result.rewrites[chunk]
    assert rewritten.splitlines() == [
        "I like tea.",
        "[no longer current: line omitted]",
        "I work remotely.",
    ]
    assert "Paris" not in rewritten
    mem.close()


def test_gate_keeps_disputed_lines_with_a_header_note(tmp_path: Path) -> None:
    """正常路径: 争议行照常交付 (正文逐字不变), 说明加在来源头一侧."""
    mem = memory(tmp_path / "a")
    add(mem, "conflict", "Carol lives in Lisbon.\nCarol lives in Madrid.")
    chunk = chunks(mem, "conflict")[0]
    result = gate_chunks(mem.store.db, "u", [chunk])

    assert chunk not in result.dropped
    assert chunk not in result.rewrites
    assert result.notes == {chunk: "[disputed]\n"}
    mem.close()


def test_citation_line_follows_its_conclusion(tmp_path: Path) -> None:
    """正常路径: 结论行不作现状时, 依附于它的引用行也不交付, 整条切片让位."""
    mem = memory(tmp_path / "a")
    add(mem, "trip", TRIP)
    add(mem, "cite", f"{CONCLUSION}\nThis is because {TRIP[:-1].lower()}.")
    chunk = chunks(mem, "cite")[0]
    before = gate_chunks(mem.store.db, "u", [chunk])
    assert before.dropped == frozenset()

    mem.decide_support("u", node_for(mem, "trip", TRIP), "withdraw", decided_by="user")
    result = gate_chunks(mem.store.db, "u", [chunk])

    assert result.dropped == frozenset({chunk})
    mem.close()


def test_search_delivers_trimmed_span_with_matching_header(tmp_path: Path) -> None:
    """正常路径: 经检索交付时, 来源头的区间与收窄后的正文指向同一段原文."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "alice", "Alice lives in Paris.\nBob lives in Lisbon.")
    add(mem, "move", "Alice moved to Berlin.")
    hits = mem.search("Bob lives in Lisbon", "u", 5)
    hit = next(item for item in hits if "Bob lives in Lisbon." in item.content)
    start, end = (int(part) for part in RANGE.search(hit.content).groups())
    source = mem.store.db.execute(
        "SELECT m.content FROM messages m JOIN chunks c ON c.message_id=m.id WHERE c.id=?",
        (hit.id,),
    ).fetchone()[0]

    assert hit.content.startswith("[request=alice ")
    assert source[start:end] == body(hit) == "Bob lives in Lisbon."
    assert "Paris" not in hit.content
    mem.close()


def test_restated_facts_are_checked_even_without_any_registration(tmp_path: Path) -> None:
    """回归: 作用域里没有任何依赖 / 状态登记时, 事实行照样核对 (快速通道不能跳过事实)."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "paris", "Alice lives in Paris.")
    add(mem, "move", "Alice moved to Berlin.")
    chunk = chunks(mem, "paris")[0]

    assert gate_chunks(mem.store.db, "u", [chunk]).dropped == frozenset({chunk})
    delivered = [
        text for text in map(body, mem.search("Alice lives in", "u", 5)) if "Paris" in text
    ]
    assert delivered == []
    mem.close()


def test_status_revoked_and_restored_are_reported_for_the_subject() -> None:
    """正常路径: 取消记为 revoked、恢复记为 restored."""
    cancelled = status_statement(CANCELLATION)
    reinstated = status_statement(REINSTATEMENT)
    assert cancelled is not None
    assert cancelled.action == STATUS_REVOKED
    assert reinstated is not None
    assert reinstated.action == STATUS_RESTORED


def test_restating_a_cancelled_rule_does_not_revive_it(tmp_path: Path) -> None:
    """必须用例「复述旧规定不能恢复」: 主体已被取消后再写一遍同样的条款, 仍不作现状;
    只有明确的恢复记录才让它回来.

    逐字重贴同一条消息会被写入门控的近重过滤拒绝, 所以复述换了措辞。
    """
    mem = memory(tmp_path / "a", support_state=1)
    restated = "The employee policy permits business class for senior employees."
    add(mem, "policy", POLICY)
    add(mem, "cancel", CANCELLATION)
    add(mem, "repost", restated)
    original = node_for(mem, "policy", POLICY)
    repost = node_for(mem, "repost", restated)

    def reason(node: str) -> str:
        return mem.resolve_support("u", [node])[node].reason

    assert (reason(original), reason(repost)) == ("revoked", "revoked")
    add(mem, "reinstate", REINSTATEMENT)
    assert (reason(original), reason(repost)) == ("root", "root")
    mem.close()
