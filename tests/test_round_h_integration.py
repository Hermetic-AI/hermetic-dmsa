"""对照请求的原始条件、两条原件的约束和明确版本。"""

from pathlib import Path

import pytest

from dmsa.memory.kernel import quote_focus, revision_prefix
from dmsa.memory.kernel.relevance_intent import scoped_match
from dmsa.memory.kernel.verbatim_intent import clean_query
from tests.test_memory_followup import CORE, FULL, _check


@pytest.mark.parametrize("switches", [CORE, FULL, (*CORE, "recheck"), (*CORE, "evidence_sets")])
def test_current_catalog(tmp_path: Path, switches: tuple[str, ...]) -> None:
    """同名册子的封面不能代替插图。"""
    q = "只查我当前的冬桥期刊册，插图最后签成什么颜色？我要核对原件。材料不齐就不回复。"
    valid = "冬桥期刊目录。插图色标为碧绿。"
    assert scoped_match(q, valid, evidence=True)
    for wrong in ("冬桥期刊目录。封面色标为碧绿。", "冬桥期刊西册目录。插图色标为碧绿。"):
        assert scoped_match(q, wrong, evidence=True) is False
    assert [hit.splitlines()[-1] for hit in _check(tmp_path, switches, q, [valid])] == [valid]


@pytest.mark.parametrize("switches", [CORE, FULL])
def test_two_records(tmp_path: Path, switches: tuple[str, ...]) -> None:
    """缺件、邻区、同题两份错字段、名额不足不能交付。"""
    q = "Provide both the parcel number and locker location. I need both records together."
    a = "Fern House parcel. The parcel number is 32A."
    b = "Fern House parcel. The locker is inside the lobby."
    for i, (lines, limit) in enumerate(
        [
            ([a, b], 2),
            ([a], 2),
            ([a, b], 1),
            ([a, b.replace("Fern", "New Fern")], 2),
            ([a, b.replace("locker", "counter")], 2),
            ([a.replace("parcel number", "receipt number"), b], 2),
        ]
    ):
        out = _check(tmp_path / str(i), switches, q, lines, limit=limit)
        assert sorted(h.splitlines()[-1] for h in out) == (sorted([a, b]) if i == 0 else [])


def test_notice_and_addendum() -> None:
    """保留两份不同原件的末尾条件，并核对事项。"""
    q = "Reproduce both visitor notices in full, keeping both conditions."
    assert clean_query(q + " Return both notices, retaining each restriction.") == q
    a = "Birch Hall notice. Visitors enter at noon; One pass per person."
    b = "Birch Hall addendum. The gate closes at dusk; Guests must leave first."
    assert quote_focus.decide(q, {"b": b, "a": a}) == ("a", "b")
    for other in [a, b.split(";")[0] + ".", b.replace("Hall", "Road"), b[:-1]]:
        assert quote_focus.decide(q, {"a": a, "b": other}) == ()


def test_ordered_history_and_gap() -> None:
    """未写入的字段留空，版本必须与请求坐标相符，同级改动不得猜先后。"""
    q = "回看版本三，查当时对此事项有效的记录。"
    rows = {"a": "南街水位最初为九米。", "b": "南街水位改为八米。", "c": "南街水位再次改为七米。"}
    assert revision_prefix.decide(q, rows, revision=3) == ("c",)
    assert revision_prefix.decide(q, rows, revision=2) == ()
    for bad in ["南街水位改为六米。", "南街水温再次改为七米。", "南街水位再次改为七次。"]:
        assert revision_prefix.decide(q, {**rows, "c": bad}, revision=3) == ()
    ask = "回看北站初版公告，开门时刻是否已经登记？"
    assert (
        revision_prefix.decide(ask, {"a": "北站初版公告的闭馆时刻为晚上九点。"}, revision=1) == ()
    )
    assert (
        revision_prefix.decide(ask, {"a": "北站最新公告的开门时刻为上午八点。"}, revision=1) == ()
    )
    assert revision_prefix.decide(ask, {"a": "北站初版公告的开门时刻为上午八点。"}, revision=1) == (
        "a",
    )


@pytest.mark.parametrize("switches", [CORE, FULL])
def test_location_restore(tmp_path: Path, switches: tuple[str, ...]) -> None:
    """撤销后空答，恢复须有同一分区和对象，不能借邻区的新值。"""
    ask = "请查后勤西区现在的药柜位置，别混进前厅。请只给该处现行安排，不要列撤销记录。"
    old = "秋园后勤西区的药柜标记为楼梯口。"
    loss = "秋园后勤西区撤销了旧的药柜标记安排。"
    new = "秋园后勤西区恢复药柜标记服务，现改为窗边。"
    for i, lines in enumerate(
        [
            [old, loss],
            [old, loss, new],
            [old, loss, new.replace("西区", "东区")],
            [old, loss, new.replace("秋园", "东园")],
        ]
    ):
        result = _check(tmp_path / str(i), switches, ask, lines)
        assert [h.splitlines()[-1] for h in result] == ([new] if i == 1 else [])


@pytest.mark.parametrize("switches", [CORE, FULL])
def test_dual_notice_limits(tmp_path: Path, switches: tuple[str, ...]) -> None:
    """有两条限制才能逐字交付，缺少末尾限制或预算不足则留空。"""
    q = "把领书通知与散场补充全文发来。两条都要，保留各自限制。"
    a = "东院公告，书本可到前台领取；领取时出示票据。"
    b = "东院补充，散场后须向西离开；演出结束前南门封闭。"
    for i, (rows, limit) in enumerate(
        [
            ([a, b], 2),
            ([a], 2),
            ([a, b], 1),
            ([a, b.split("；")[0] + "。"], 2),
            ([a, b.replace("东院", "西院")], 2),
        ]
    ):
        result = _check(tmp_path / str(i), switches, q, rows, limit=limit)
        assert sorted(h.splitlines()[-1] for h in result) == (sorted([a, b]) if i == 0 else [])


@pytest.mark.parametrize("switches", [CORE, FULL])
def test_explicit_chain(tmp_path: Path, switches: tuple[str, ...]) -> None:
    """交接双方、签字人和事项必须对应，失权、近名与断链留空。"""
    q = (
        "Show the grant and Kip's signed choice. Include the original grant, transfer "
        "and successor's signed decision. Exclude former-holder comments."
    )
    grant = "Only Gail West held authority to approve a conductor."
    move = "Gail West transferred all conductor approval to Kip Fox."
    signed = "Kip signed the final choice of a violinist."
    opinion = "Gail later suggested a pianist."
    good = [grant, move, signed]
    for i, lines in enumerate(
        [
            [*good, opinion],
            [grant, move, signed.replace("Kip", "Kipp")],
            [move, signed],
            [grant, move.replace("conductor", "venue"), signed],
            [grant, move, "Kip Fox has lost authority.", signed],
            [grant, signed, move],
            [grant, move, signed.replace("Kip", "Gail")],
            [grant, move.replace("Gail West", "Gary"), signed],
            [*good, signed.replace("violinist", "singer")],
        ]
    ):
        out = _check(tmp_path / str(i), switches, q, lines)
        assert sorted(x.splitlines()[-1] for x in out) == (sorted(good) if i == 0 else [])


def test_signed_receipt() -> None:
    """同一动作的草稿、其他物品的已签收据和未签单不能代答。"""
    from dmsa.memory.kernel.delegation_focus import decide

    q = "Which cable appears on the approved job sheet? Only the signed record counts."
    a = "The engineer signed the job sheet for a long cable."
    assert decide(q, {"a": a}) == ("a",)
    for bad in [
        a.replace("cable", "lamp"),
        a.replace("signed", "never signed"),
        a.replace("signed", "drafted"),
    ]:
        assert decide(q, {"a": bad}) == ()


def test_effective_header_binds_only_adjacent_reference() -> None:
    """只有紧邻正文明确回指生效日才跨句读日期。"""
    from dmsa.memory.kernel.effective_focus import decide

    q = "Which room applies from the change date, and what is the limitation?"
    text = (
        "Effective from 2032-06-03 for Lake Club. The club moves to Room 7 "
        "from that date; senior members only."
    )
    assert decide(q, {"x": text}, day="2032-06-02") == ()
    assert decide(q, {"x": text}, day="2032-06-03") == ("x",)
    assert decide(
        q, {"x": text.replace("The club", "Another notice. The club")}, day="2032-06-03"
    ) != ("x",)


@pytest.mark.parametrize("switches", [CORE, FULL])
def test_two_chinese_records(tmp_path: Path, switches: tuple[str, ...]) -> None:
    """同标题两条登记须分别回答编号和位置。"""
    q = "交接白塔仓柜时，号码和钥匙位置两个原始登记都要。两条记录需要一起核对。"
    a = "白塔仓柜。仓柜号为一号。"
    b = "白塔仓柜。钥匙放在小桌。"
    for i, rows in enumerate(
        [[a, b], [a], [b], [a, b.replace("钥匙", "挂锁")], [a, b.replace("白塔", "青塔")]]
    ):
        out = _check(tmp_path / str(i), switches, q, rows)
        assert sorted(hit.splitlines()[-1] for hit in out) == (sorted([a, b]) if i == 0 else [])


def test_current_role_has_named_owner() -> None:
    """登记簿缺少地点信息不能推断负责人。"""
    ask = "Who is the present guide for Green Marsh?"
    assert revision_prefix.decide(ask, {"x": "The guide for Green Marsh is Joy Lee."}) == ("x",)
    assert revision_prefix.decide(ask, {"x": "The guide for Green Hill is Joy Lee."}) == ()
    assert (
        revision_prefix.decide(ask, {"x": "The earliest guidebook names Joy Lee as the guide."})
        == ()
    )
