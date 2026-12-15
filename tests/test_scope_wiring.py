"""条件化更新开关的接线: 方向 01 的可见断言进入闸门、事实判定与事实视图, 两个开关各自独立.

01 的条件文法目前只覆盖中文, 这里的语料都是中文; 英文句子 01 不登记断言, 走不到接线。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dmsa.memory import CodingMemory
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.kernel.support_policy_gate import scope_gate, visible_fact_hits
from dmsa.memory.kernel.support_revision import query_context
from dmsa.memory.kernel.support_state import SupportContext, resolve_support
from tests.support_state_support import add, body, client, http_find
from tests.test_search_view_consistency import GENERAL_QUESTION, moved

COFFEE = "我喜欢在工作日喝咖啡。"
TEA = "我喜欢在周末喝茶。"
MILK = "工作日改喝牛奶，不再喝咖啡，周末不变。"
RULE = "国内标准500元。"
EXCEPTION = "国内标准500元，仅北京4月为650元。"
WEEKDAY = "工作日我喜欢喝什么？"
WEEKEND = "周末我喜欢喝什么？"
ANY_DAY = "我喜欢喝什么？"
LIMIT = "国内标准是多少？"
DAY = "2026-12-15"
ANY_REV = 2**63 - 1


def drinks(path: Path, **switches: int) -> CodingMemory:
    """工作日咖啡、周末茶, 之后把工作日改成牛奶 (周末不变)."""
    mem = CodingMemory(path, policy=SearchPolicy(**switches))
    add(mem, "coffee", COFFEE)
    add(mem, "tea", TEA)
    add(mem, "milk", MILK)
    return mem


def served_at(mem: CodingMemory, query: str, **extra: Any) -> list[str]:
    """在一个已建好的库上检索, 返回正文 (去掉来源头)."""
    return [hit.content.split("]\n", 1)[1] for hit in mem.search(query, "u", 5, **extra)]


def served(path: Path, query: str, **switches: int) -> list[str]:
    """按给定开关建库检索, 返回正文 (与开关组合之间比较, 不看名次)."""
    mem = drinks(path, **switches)
    texts = served_at(mem, query)
    mem.close()
    return texts


def mid_of(mem: CodingMemory, request: str) -> str:
    """返回某条请求对应消息的 ID."""
    row = mem.store.db.execute(
        "SELECT m.id FROM messages m JOIN requests r ON r.user_id=m.user_id "
        "AND r.request_id=m.request_id WHERE m.user_id='u' AND r.request_id=?",
        (request,),
    ).fetchone()
    return str(row[0])


def chunk_of(mem: CodingMemory, request: str) -> str:
    """返回承载某条请求消息的切片 ID."""
    row = mem.store.db.execute(
        "SELECT c.id FROM chunks c JOIN messages m ON m.id=c.message_id "
        "JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id "
        "WHERE c.user_id='u' AND r.request_id=?",
        (request,),
    ).fetchone()
    return str(row[0])


def test_query_context_comes_from_the_claim_grammar() -> None:
    """正常路径 / 边界: 查询里的条件被解析成语境 (英文问句走英文词表); 不认识的句子与空查询
    是空语境."""
    assert query_context(WEEKEND) == (("day_class", "weekend"),)
    assert query_context("What do I like to drink on weekends?") == (("day_class", "weekend"),)
    assert query_context("Where does Alice live?") == ()
    assert query_context("") == ()


def test_conditional_claim_returns_to_candidates_when_both_are_on(tmp_path: Path) -> None:
    """正常路径: 四种开关组合下, 周末问法与工作日问法各自交付的内容.

    只开 05 时带条件的「周末喝茶」被同键的最新取值 (牛奶) 取代, 周末问法什么都查不到;
    接上 01 后它重新进入候选。工作日问法下被更正的咖啡在 05 或 01 任一打开时都不再交付。
    """
    assert served(tmp_path / "off", WEEKEND) == [TEA, COFFEE]
    assert served(tmp_path / "05", WEEKEND, support_state=1) == []
    assert served(tmp_path / "01", WEEKEND, scope_revision=1) == [TEA]
    assert served(tmp_path / "both", WEEKEND, support_state=1, scope_revision=1) == [TEA]

    assert served(tmp_path / "05d", WEEKDAY, support_state=1) == [MILK]
    assert served(tmp_path / "01d", WEEKDAY, scope_revision=1) == [MILK]
    assert served(tmp_path / "bothd", WEEKDAY, support_state=1, scope_revision=1) == [MILK]


def test_scope_revision_alone_applies_only_the_claim_visibility(tmp_path: Path) -> None:
    """边界: 只开 01 时只按 01 的可见性核对 —— 不带条件维度的问法保留各个条件取值;
    英文搬迁由英文词表登记成 home 断言, 旧住址不再作为现状交付."""
    mem = drinks(tmp_path / "a", scope_revision=1)
    chunks = [chunk_of(mem, name) for name in ("coffee", "tea", "milk")]

    gate = scope_gate(mem.store.db, "u", chunks, query=ANY_DAY)
    assert gate.dropped == {chunk_of(mem, "coffee")}
    assert TEA in served_at(mem, ANY_DAY)
    assert COFFEE not in served_at(mem, ANY_DAY)
    mem.close()

    plain = CodingMemory(tmp_path / "b", policy=SearchPolicy(scope_revision=1))
    moved(plain)
    delivered = [body(hit) for hit in plain.search(GENERAL_QUESTION, "u", 5)]

    assert delivered == ["Alice moved to Berlin."]
    plain.close()


def test_support_state_alone_never_reads_the_claim_tables(tmp_path: Path) -> None:
    """边界: 把 01 的两张表改名藏起来, 只开 05 的检索照常工作且结果不变 —— 它不读 01 的账本.

    表不在而两个开关都开时, 接线退回「没有断言可依」, 行为与只开 05 相同。
    """
    mem = drinks(tmp_path / "a", support_state=1)
    before = (served_at(mem, WEEKDAY), served_at(mem, WEEKEND))
    mem.store.db.execute("ALTER TABLE scope_claims RENAME TO hidden_claims")
    mem.store.db.execute("ALTER TABLE scope_overrides RENAME TO hidden_overrides")

    assert (served_at(mem, WEEKDAY), served_at(mem, WEEKEND)) == before

    mem.policy = SearchPolicy(support_state=1, scope_revision=1)
    assert served_at(mem, WEEKDAY) == [MILK]
    assert served_at(mem, WEEKEND) == []
    mem.close()


def test_exception_keeps_the_general_rule_and_annotates_it(tmp_path: Path) -> None:
    """正常路径: 「仅北京 4 月为 650 元」是例外, 不删掉一般规则 500 元, 只在来源头加说明.

    4 月的日期上例外本身适用、照常交付; 6 月的日期上例外不适用、不作现状; 一般规则
    两个日期都交付并带 [exception] 说明。只开 05 不认识例外, 原样交付且没有说明。
    """
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(support_state=1, scope_revision=1))
    add(mem, "rule", RULE)
    add(mem, "except", EXCEPTION)
    april = mem.search(LIMIT, "u", 5, valid_at="2026-04-10")
    june = mem.search(LIMIT, "u", 5, valid_at="2026-06-10")

    assert sorted(body(hit) for hit in april) == sorted([EXCEPTION, RULE])
    assert [body(hit) for hit in june] == [RULE]
    for hit in april + june:
        # 说明只加在一般规则那一条上, 且位于正文之前; 例外本身照常交付。
        noted = "[exception]" in hit.content
        assert noted is (body(hit) == RULE)
        assert hit.content.index("[exception]") < hit.content.index(RULE) if noted else True
    assert all(RULE in hit.content for hit in june)

    mem.policy = SearchPolicy(support_state=1)
    plain = mem.search(LIMIT, "u", 5, valid_at="2026-06-10")
    assert sorted(body(hit) for hit in plain) == sorted([EXCEPTION, RULE])
    assert all("[exception]" not in hit.content for hit in plain)
    mem.close()


def test_history_lookup_sees_the_value_known_then(tmp_path: Path) -> None:
    """正常路径: 回看更正之前的版本, 工作日仍是咖啡; 更正之后是牛奶, 咖啡不再出现."""
    http = client(drinks(tmp_path / "a", support_state=1, scope_revision=1))

    # 事实视图的正文取事实行的原文 (同一句可能带 / 不带句末句号各一行, 按去掉句号后比较)。
    def asked(query: str, revision: int) -> set[str]:
        return {text.rstrip("。") for text in http_find(http, query, known_at_revision=revision)}

    assert asked(WEEKDAY, 2) == {COFFEE.rstrip("。")}
    assert asked(WEEKEND, 2) == {TEA.rstrip("。")}
    assert asked(WEEKDAY, 3) == {MILK.rstrip("。")}
    assert asked(WEEKEND, 3) == {TEA.rstrip("。")}


def test_resolve_support_honours_the_query_context(tmp_path: Path) -> None:
    """正常路径: 统一核验入口带上查询原文后按语境判定; 不带查询时只表达被取代的断言."""
    mem = drinks(tmp_path / "a", support_state=1, scope_revision=1)
    nodes = {
        body.rstrip("。"): f"fact\x1fu\x1f{mid_of(mem, name)}\x1f{body.rstrip('。')}"
        for name, body in (("coffee", COFFEE), ("tea", TEA), ("milk", MILK))
    }
    coffee, tea, milk = COFFEE.rstrip("。"), TEA.rstrip("。"), MILK.rstrip("。")

    def by_body(verdicts: dict[str, Any]) -> dict[str, tuple[str, str]]:
        return {
            key.split("\x1f")[3]: (verdict.state.value, verdict.reason)
            for key, verdict in verdicts.items()
        }

    asked = by_body(mem.resolve_support("u", list(nodes.values()), query=WEEKEND))
    assert asked[coffee][0] == "withdrawn"
    assert asked[tea] == ("supported", "supported")
    assert asked[milk] == ("withdrawn", "context")

    unasked = by_body(mem.resolve_support("u", list(nodes.values()), query=ANY_DAY))
    assert (unasked[tea], unasked[milk]) == (("supported", "supported"),) * 2

    # 不带查询原文: 05 自己的规则 —— 它不认识条件, 同键的最新取值 (牛奶) 取代了茶。
    naive = by_body(resolve_support(mem.store.db, SupportContext("u"), list(nodes.values())))
    assert naive[tea] == ("withdrawn", "superseded")
    mem.close()


def test_visible_fact_hits_and_scope_gate_drop_only_what_01_hides(tmp_path: Path) -> None:
    """正常路径: 事实视图过滤与切片核对都只看 01 登记过的断言, 其余照原样返回."""
    mem = drinks(tmp_path / "a", scope_revision=1)
    db = mem.store.db
    hits = [
        SearchHit("a", f"[source={mid_of(mem, 'coffee')}] {COFFEE}", 1.0),
        SearchHit("b", f"[source={mid_of(mem, 'tea')}] {TEA}", 1.0),
        SearchHit("c", "[source=elsewhere] 我喜欢爬山。", 1.0),
    ]

    kept = [hit.id for hit in visible_fact_hits(db, "u", hits, query=WEEKEND)]
    gate = scope_gate(
        db, "u", [chunk_of(mem, name) for name in ("coffee", "tea", "milk")], query=WEEKEND
    )

    assert kept == ["b", "c"]
    assert gate.dropped == {chunk_of(mem, "coffee"), chunk_of(mem, "milk")}
    assert (gate.rewrites, gate.notes) == ({}, {})
    assert gate.checked == 3
    mem.close()


def test_entries_agree_under_both_switches(tmp_path: Path) -> None:
    """正常路径: HTTP 入口与内部检索在两个开关都开时给出一致的现状."""
    mem = drinks(tmp_path / "a", support_state=1, scope_revision=1)
    http = client(mem)

    # HTTP 先走事实视图 (正文不带句末句号), 内部检索走切片; 两者给出同一条现状。
    assert http_find(http, WEEKEND) == [TEA.rstrip("。")]
    assert http_find(http, WEEKDAY) == [MILK.rstrip("。")]
    assert (served_at(mem, WEEKEND), served_at(mem, WEEKDAY)) == ([TEA], [MILK])
    mem.close()
