"""完整证据组合开关的接线: 最终选取的优先序.

03 的建组、覆盖贪心与替换是它自己的算法 (见 tests/test_evidence_sets.py); 这里只验证接线:
子问题规格从查询派生、03 选中的候选排在前面而其余候选不丢、05 把带完整依据的结论连同
依据登记为一组 (依据不在候选里时补进来并过闸门)、开关关闭时顺序不变。
"""

from __future__ import annotations

from pathlib import Path

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.support_sets import query_specs
from tests.support_state_support import CONCLUSION, POLICY, TRIP, add, bodies

STANDUP = "Team standup is at ten."
NOTES = "Standup notes are kept in the wiki."
BERLIN_TRIP = "Alice moved to Berlin."


def served(mem: CodingMemory, query: str) -> list[str]:
    """走内部检索入口, 返回正文的列表."""
    return bodies(mem.search(query, "u", 8))


def order(
    path: Path, texts: tuple[str, ...], query: str, top_k: int = 8, **switches: int
) -> list[int]:
    """写入几段文本并检索, 返回交付顺序对应的写入序号."""
    mem = CodingMemory(path, policy=SearchPolicy(**switches))
    for index, text in enumerate(texts):
        mem.add(f"m{index}", "u", "s", [SourceMessage("user", text)])
    found = bodies(mem.search(query, "u", top_k))
    mem.close()
    return [texts.index(text) for text in found]


def test_query_specs_come_from_the_query() -> None:
    """正常路径 / 边界: 英文实词、数字与中文词段各成一个必需子问题; 虚词不成子问题.

    问到数额与期限时, 领域词典再补上答案成分 (数额、期限、随之而来的例外); 关掉词典
    回到只有查询词。
    """
    english = query_specs("What is the current city of residence of Alice?")
    assert tuple(spec.facet for spec in english) == ("current", "city", "residence", "alice")
    assert english[-1].keywords == ("alice", "Alice", "ALICE")
    chinese = query_specs("500元的住宿上限还有效吗？")
    assert chinese[0].facet == "500"
    assert any("住宿" in spec.facet for spec in chinese)
    assert [spec.facet for spec in chinese[-3:]] == ["amount", "validity", "exception"]
    assert all(spec.required for spec in chinese)
    words_only = query_specs("500元的住宿上限还有效吗？", dictionary=False)
    assert words_only == chinese[:-3]
    assert query_specs("的了吗") == ()
    # 查询词与成分同名 (amount) 时只留成分那一条。
    assert [spec.facet for spec in query_specs("amount due")] == [
        "due",
        "amount",
        "validity",
        "exception",
    ]


LONG_BERLIN = (
    "Alice moved to Berlin last spring, where she joined the platform team "
    "and started working on the new billing service with two other engineers."
)


def one_group(path: Path, **switches: int) -> CodingMemory:
    """结论只有一组依据 (政策条款 且 出差安排) 的最小语料; 问法本身召回不到出差安排."""
    mem = CodingMemory(path, policy=SearchPolicy(**switches))
    add(mem, "trip", TRIP)
    add(mem, "policy", POLICY)
    add(
        mem,
        "cite",
        "\n".join(
            (CONCLUSION, f"This is because {POLICY[:-1]} and {TRIP[0].lower() + TRIP[1:-1]}.")
        ),
    )
    return mem


def test_relevance_order_is_kept_when_everything_fits(tmp_path: Path) -> None:
    """边界: 条数与预算都装得下时不存在取舍 —— 开关打开前后顺序完全相同.

    03 在覆盖增益相同时先取更短的证据; 把它的方案直接当作优先序, 首条会变成更短但
    不对口的证据。所以装得下时保持相关度顺序。
    """
    texts = (STANDUP, NOTES, LONG_BERLIN)
    query = "standup berlin"
    before = order(tmp_path / "off", texts, query)

    assert before == [2, 0, 1]
    assert order(tmp_path / "on", texts, query, evidence_sets=1) == before
    assert order(tmp_path / "both", texts, query, evidence_sets=1, support_state=1) == before


def test_selection_applies_when_not_everything_fits(tmp_path: Path) -> None:
    """正常路径: 候选条数超过 top_k 时由 03 选取 —— 各覆盖一个子问题的两条先交付.

    相关度顺序下 top_k=2 交付 (命中稀有词的长证据, 第一条短证据); 03 按子问题覆盖
    选取两条短的 (各覆盖一个子问题), 重复覆盖的那条让位。
    """
    texts = (STANDUP, NOTES, LONG_BERLIN)
    query = "standup berlin"

    assert order(tmp_path / "off", texts, query, top_k=2) == [2, 0]
    assert order(tmp_path / "on", texts, query, evidence_sets=1, top_k=2) == [0, 2]


REVISED = "The hotel limit was revised."
LIMIT = "The hotel limit is 500 yuan."
RULE = "The domestic travel hotel limit is 500 yuan."
APPLIES = "In Beijing the special table applies for April trips."
TABLE = "Table B sets the Beijing April limit at 650 yuan."


def test_domain_dictionary_prefers_the_line_with_the_amount(tmp_path: Path) -> None:
    """正常路径: 查询词相同的两条里, 只有领域词典的成分规格能分出「带数额」的那一条.

    只按查询词 (hotel、limit) 两条打平, 03 取更短的那条 (没有数额); 补上「数额」这个
    子问题之后, 带 500 元的那条先交付。
    """
    chosen = order(
        tmp_path / "on", (REVISED, LIMIT), "What is the hotel limit?", 1, evidence_sets=1
    )
    assert chosen == [1]


def test_exception_amount_keeps_its_slot_next_to_the_general_rule(tmp_path: Path) -> None:
    """边界: 只放得下两条时交付一般规则与例外的数额, 「适用哪张表」的提示句不挤占名额."""
    texts = (RULE, APPLIES, TABLE)
    question = "What is the Beijing April domestic hotel limit?"

    assert order(tmp_path / "pairs", texts, question, 2, evidence_sets=1) == [0, 2]
    # 装得下时保持相关度顺序, 三条都在。
    assert sorted(order(tmp_path / "wide", texts, question, 5, evidence_sets=1)) == [0, 1, 2]


def test_registered_group_bring_the_premises_along(tmp_path: Path) -> None:
    """正常路径: 结论带完整依据时, 依据所在的切片不在候选里也补进来, 与结论一起交付."""
    question = "book business class"
    plain = one_group(tmp_path / "plain", support_state=1)
    without = served(plain, question)
    plain.close()
    assert CONCLUSION in without[0]
    assert TRIP not in without

    mem = one_group(tmp_path / "sets", support_state=1, evidence_sets=1)
    delivered = served(mem, question)

    assert CONCLUSION in delivered[0]
    assert POLICY in delivered
    assert TRIP in delivered
    mem.close()


def test_registered_groups_need_the_support_switch(tmp_path: Path) -> None:
    """边界: 只开 03 (不开证据状态) 时不读 05 的依赖图, 不会把依据补进候选."""
    mem = one_group(tmp_path / "sets", evidence_sets=1)
    delivered = served(mem, "book business class")

    assert CONCLUSION in delivered[0]
    assert TRIP not in delivered
    mem.close()
