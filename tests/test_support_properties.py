"""单值属性取值更替: 主语相同的属性陈述, 后来者取代先前者 (任务书: 事实抽取覆盖度).

事实索引只认几种固定句式, ``My dog is named Bella now.`` ``My passport expires in 2035.``
这类陈述进不了事实层。证据状态层的读取与同步扫描显式引用的同一趟把它们按写入版本登记进
``support_properties``; 同一 (主体, 属性) 取值不同的旧陈述不再作现状, 取值相同的复述
互不取代, 同一版本里并列的不同取值判为争议。开关关闭时闸门不拦, 新旧两行照旧交付。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from dmsa.memory.kernel.support_properties import current_properties, index_properties
from dmsa.memory.kernel.support_property_grammar import Property, property_statement
from tests.support_state_support import (
    add,
    client,
    find,
    http_add,
    http_find,
    memory,
    mid_of,
    node_for,
    state,
)

TODAY = date.today().isoformat()
NAME_OLD, NAME_NEW = "Our team is called Atlas.", "Our team is named Phoenix now."
EXPIRY_OLD = "My passport expires in 2035."
EXPIRY_NEW = "My passport was renewed and expires in 2040."
TIME_OLD, TIME_NEW = (
    "Dentist appointment is on Friday 3pm.",
    "Dentist appointment was moved to Monday 9am.",
)
PRICE_OLD, PRICE_NEW = (
    "The gym membership costs 30 dollars.",
    "The gym membership costs 50 dollars now.",
)
LIMIT_OLD = "Domestic travel hotel limit is 500 yuan."
LIMIT_NEW = "From 2025 the domestic travel hotel limit changed to 600 yuan."
RENT_OLD = "The rent is 1200 USD."
NAME_QUERY = "What is our team called?"

STATEMENTS = (
    ("Our team is called Atlas.", "our team", "name", "atlas", ""),
    ("Our team is named Phoenix now.", "our team", "name", "phoenix", ""),
    ("My dog's name is Bella.", "my dog", "name", "bella", ""),
    ("- My dog is called Bella.", "my dog", "name", "bella", ""),
    ("My passport expires in 2035.", "my passport", "expiry", "2035", ""),
    ("The pass expires on March 1st, 2026.", "pass", "expiry", "2026-03-01", ""),
    ("The pass expires 1st of March, 2026.", "pass", "expiry", "2026-03-01", ""),
    ("The pass expires on 2026-3-1.", "pass", "expiry", "2026-03-01", ""),
    ("The pass expires in March 2030.", "pass", "expiry", "march 2030", ""),
    ("Dentist appointment is on Friday 3pm.", "dentist appointment", "time", "friday 3pm", ""),
    (
        "Dentist appointment was moved to Monday 9am.",
        "dentist appointment",
        "time",
        "monday 9am",
        "",
    ),
    ("The meeting is scheduled for Tuesday 10:00.", "meeting", "time", "tuesday 10:00", ""),
    ("The gym membership costs 30 dollars.", "gym membership", "price", "30 dollars", ""),
    ("The rent is 1200 USD.", "rent", "price", "1200 usd", ""),
    ("The monthly fee is 200 yuan now.", "monthly fee", "price", "200 yuan", ""),
    (LIMIT_OLD, "domestic travel hotel limit", "price", "500 yuan", ""),
    (LIMIT_NEW, "domestic travel hotel limit", "price", "600 yuan", "2025-01-01"),
    ("Since March 2026 the rent is 1300 USD.", "rent", "price", "1300 usd", "2026-03-01"),
    ("As of 2026-03-01 the standup is at 10:00.", "standup", "time", "10:00", "2026-03-01"),
    ("项目现在叫猎户座。", "项目", "name", "猎户座", ""),
    ("订阅到期日为2026年3月1日。", "订阅", "expiry", "2026年3月1日", ""),
    ("牙医预约改到周五上午10点。", "牙医预约", "time", "周五上午10点", ""),
    ("月费为30元。", "月费", "price", "30元", ""),
    ("国内差旅住宿上限为500元。", "国内差旅住宿上限", "price", "500元", ""),
    ("自2025年起国内差旅住宿上限改为600元。", "国内差旅住宿上限", "price", "600元", "2025-01-01"),
)
OTHER_LINES = (
    "I like hiking and reading.",
    "我喜欢徒步和阅读。",
    "If the pass expires in 2035, we need to renew it.",
    "如果通行证2035年到期，需要续期。",
    "The office is on the third floor.",
    "My dog is named 123.",
    "Does the pass expire in 2035?",
    "We moved to Boston last year.",
    "The warranty expires when the contract ends.",
    "Our team is called Atlas is the best",
    "Our team is called Atlas, right?",
    "Since the pass expired, we renewed it.",
    "From March the rent is 1300 USD.",
)
CHANGES = (
    (NAME_OLD, NAME_NEW, NAME_QUERY),
    (EXPIRY_OLD, EXPIRY_NEW, "When does my passport expire?"),
    (TIME_OLD, TIME_NEW, "When is the dentist appointment?"),
    (PRICE_OLD, PRICE_NEW, "How much does the gym membership cost?"),
    (LIMIT_OLD, LIMIT_NEW, "What is the domestic travel hotel limit?"),
)


@pytest.mark.parametrize(("text", "subject", "relation", "value", "effective"), STATEMENTS)
def test_grammar_recognises_single_valued_properties(text, subject, relation, value, effective):
    """正常路径: 名字、到期、时间、数额四类陈述 (中英文) 认出主体、属性、取值与生效日."""
    assert property_statement(text) == Property(subject, relation, value, effective)


@pytest.mark.parametrize("text", OTHER_LINES)
def test_grammar_leaves_other_lines_alone(text) -> None:
    """边界: 可并列的偏好、假设句、疑问句、代词主语与取值类型不符的行都不算属性陈述.

    句首写了生效时间却认不出是哪一天 (``From March …``) 的行也不登记, 免得提前取代旧取值。
    """
    assert property_statement(text) is None


def test_equivalent_dates_are_one_value_and_subjects_ignore_articles() -> None:
    """边界: 等价的日期写法并成一个取值; 冠词不同的主语是同一个主体."""
    spelled = ("on March 1st, 2026.", "1st of March, 2026.", "on 2026-3-1.")
    stated = [property_statement(f"The pass expires {tail}") for tail in spelled]
    assert {item.value for item in stated} == {"2026-03-01"}
    assert property_statement("This pass expires in 2030.").subject == stated[0].subject == "pass"


@pytest.mark.parametrize(("old", "new", "query"), CHANGES)
def test_newer_value_supersedes_the_older_one(tmp_path: Path, old, new, query) -> None:
    """正常路径: 取值被换掉的旧陈述不再交付, 判定指向取代它的那一行; 新陈述有效."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "old", old)
    assert find(mem, query) == [old]

    add(mem, "new", new)

    stale, current = node_for(mem, "old", old), node_for(mem, "new", new)
    assert find(mem, query) == [new]
    assert state(mem, stale)[:2] == ("withdrawn", "superseded")
    assert mem.resolve_support("u", [stale])[stale].successors == (current,)
    # 新陈述本身有效; 既是属性陈述又是状态行时 (「was renewed and expires in …」) 原因随状态行。
    assert state(mem, current)[0] == "supported"
    mem.close()


def test_restating_the_same_value_does_not_supersede(tmp_path: Path) -> None:
    """边界: 取值相同的复述互不取代 (改写措辞不构成更替), 即使复述写得更晚."""
    mem = memory(tmp_path / "a", support_state=1)
    first, again = "My dog is named Bella.", "My dog's name is Bella."
    add(mem, "first", first)
    add(mem, "again", again)

    assert set(find(mem, "What is my dog called?")) == {first, again}
    for request, line in (("first", first), ("again", again)):
        assert state(mem, node_for(mem, request, line))[0] == "supported"
    mem.close()


def test_earlier_revision_still_shows_the_old_value(tmp_path: Path) -> None:
    """边界: 回看更早的版本时, 后来才写入的取值不倒流."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "old", NAME_OLD)
    known = mem.store.revision("u")
    add(mem, "new", NAME_NEW)
    stale = node_for(mem, "old", NAME_OLD)

    assert state(mem, stale, known_rev=known)[:2] == ("supported", "root")
    assert state(mem, stale)[:2] == ("withdrawn", "superseded")
    mem.close()


def test_effective_date_decides_when_the_old_value_is_replaced(tmp_path: Path) -> None:
    """边界: 句首写明生效日的陈述, 到那一天才取代旧取值; 回看此前的日期仍是旧值."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "old", RENT_OLD)
    add(mem, "new", "From 2099 the rent is 1300 USD.")
    current = node_for(mem, "old", RENT_OLD)
    future = node_for(mem, "new", "From 2099 the rent is 1300 USD.")

    assert state(mem, future, valid_at="2098-12-31")[0] == "supported"  # 陈述本身成立
    assert state(mem, current, valid_at="2098-12-31")[:2] == ("supported", "root")
    assert state(mem, current, valid_at="2099-01-01")[:2] == ("withdrawn", "superseded")
    assert state(mem, current)[:2] == ("supported", "root")  # 今天还没到 2099 年
    mem.close()


def test_switch_off_and_switch_closed_again_restore_previous_behaviour(
    tmp_path: Path,
) -> None:
    """开关: 默认配置不拦; 打开过再关掉, 新旧两行重新一起交付."""
    path = tmp_path / "a"
    mem = memory(path, support_state=1)
    add(mem, "old", NAME_OLD)
    add(mem, "new", NAME_NEW)
    assert find(mem, NAME_QUERY) == [NAME_NEW]
    mem.close()

    reopened = memory(path)  # 默认配置: 开关关闭, 新旧行重新一起交付
    assert set(find(reopened, NAME_QUERY)) == {NAME_OLD, NAME_NEW}
    reopened.close()

    fresh = memory(tmp_path / "fresh")  # 从头就是默认配置
    add(fresh, "old", NAME_OLD)
    add(fresh, "new", NAME_NEW)
    assert set(find(fresh, NAME_QUERY)) == {NAME_OLD, NAME_NEW}
    fresh.close()


def test_two_values_in_one_message_are_contested_not_ordered(tmp_path: Path) -> None:
    """边界: 同一条消息的两个不同取值分不出先后 —— 与事实层同键并列同一口径, 判为争议."""
    mem = memory(tmp_path / "a", support_state=1)
    first, second = "Our team is called Zeta.", "Our team is called Alpha."
    add(mem, "both", f"{first}\n{second}")
    nodes = [node_for(mem, "both", line) for line in (first, second)]

    # 两条都带说明交付 (争议是现状的一种), 所以整条消息都在。
    assert find(mem, NAME_QUERY) == [f"{first}\n{second}"]
    for own, other in ((nodes[0], nodes[1]), (nodes[1], nodes[0])):
        verdict = mem.resolve_support("u", [own])[own]
        assert (verdict.state.value, verdict.reason, verdict.successors) == (
            "disputed",
            "conflict",
            (other,),
        )
    mem.close()


def test_multi_line_message_keeps_its_unrelated_lines(tmp_path: Path) -> None:
    """正常路径: 多行消息里只有被取代的那一行不交付, 其余各行照常."""
    mem = memory(tmp_path / "a", support_state=1)
    kept = "The office is on the third floor."
    add(mem, "first", f"{kept}\n{NAME_OLD}")
    add(mem, "second", NAME_NEW)

    delivered = find(mem, f"{NAME_QUERY} Which floor is the office on?")

    assert kept in delivered
    assert not any("Atlas" in text for text in delivered)
    mem.close()


def test_another_users_statement_does_not_supersede(tmp_path: Path) -> None:
    """边界: 别的作用域里的同一主体、同一属性是另一回事."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "old", NAME_OLD)
    add(mem, "theirs", "Our team is called Omega.", user="v")

    assert set(find(mem, NAME_QUERY)) == {NAME_OLD}
    assert find(mem, NAME_QUERY, user="v") == ["Our team is called Omega."]
    mem.close()


CONCLUSION = "The Atlas project is approved."
CITED = f"{CONCLUSION}\nThis is because our team is called Atlas."


def delivered_as_current(delivered: list[str], line: str) -> bool:
    """检索结果里是否有某一行作为现状交付 (整行, 不是被收窄掉的旧行)."""
    return any(part == line for text in delivered for part in text.splitlines())


def test_supersession_propagates_through_the_dependency_graph(tmp_path: Path) -> None:
    """三处一致: 被取代的陈述不能再支撑依赖它的结论, HTTP、内部检索与增量索引同结论."""
    mem = memory(tmp_path / "a", support_state=1)
    http = client(mem)
    http_add(http, "old", NAME_OLD)
    http_add(http, "cite", CITED)
    question = "Is the Atlas project approved?"
    assert delivered_as_current(http_find(http, question), CONCLUSION)
    conclusion = node_for(mem, "cite", CONCLUSION)
    assert state(mem, conclusion)[:2] == ("supported", "supported")
    assert mem.sync_support("u")["rebuilt"] is True

    http_add(http, "new", NAME_NEW)

    for delivered in (http_find(http, question), find(mem, question)):
        assert not delivered_as_current(delivered, CONCLUSION)
        assert not delivered_as_current(delivered, NAME_OLD)
    assert state(mem, conclusion)[:2] == ("pending", "support_lost")
    assert state(mem, node_for(mem, "old", NAME_OLD))[:2] == ("withdrawn", "superseded")
    report: dict[str, object] = mem.sync_support("u")
    assert (report["rebuilt"], report["touched"], report["changed"]) == (False, 2, 2)
    assert mem.verify_support_index("u")["consistent"] is True
    mem.close()


def test_index_registration_is_idempotent_and_revision_aware(tmp_path: Path) -> None:
    """索引: 重复扫描不重复登记; 查询按版本与有效日取最新一档, 只看本作用域."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "old", NAME_OLD)
    known = add(mem, "new", NAME_NEW)
    db, subject = mem.store.db, "our team"

    assert find(mem, NAME_QUERY) == [NAME_NEW]  # 读取路径触发扫描
    assert index_properties(db, "u", mid_of(mem, "old"), NAME_OLD, 1) == 0
    newest = current_properties(db, "u", subject, "name", TODAY, known)
    assert [(row.value, row.revision) for row in newest] == [("phoenix", known)]
    earlier = current_properties(db, "u", subject, "name", TODAY, known - 1)
    assert [row.value for row in earlier] == ["atlas"]
    assert current_properties(db, "someone-else", subject, "name", TODAY, known) == ()
    mem.close()
