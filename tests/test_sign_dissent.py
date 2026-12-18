"""签字授权不能被旁人或同名前缀的无权意见撤销。"""

import pytest

from dmsa.memory.kernel.delegation_focus import decide

QUERY = "我要核对青禾社的桌布，只引授权规则和有权人签字的选择。"
GRANT = "青禾社的桌布只授权黄雨一人拍板。"
CHOICE = "黄雨签字选定青禾社的桌布为白色。"


@pytest.mark.parametrize(
    "dissent",
    [
        "黄雨青无权决定青禾社的桌布，但偏爱青色。",
        "方明无权决定青禾社的桌布，但偏爱红色。",
    ],
)
@pytest.mark.parametrize("before_grant", [True, False])
def test_non_owner_denial_does_not_revoke(dissent: str, before_grant: bool) -> None:
    """他人或更长同名前缀的意见不改变现任签字权。"""
    rows = {"dissent": dissent, "grant": GRANT, "choice": CHOICE}
    if not before_grant:
        rows = {"grant": GRANT, "dissent": dissent, "choice": CHOICE}
    assert decide(QUERY, rows) == ("grant", "choice")


def test_current_owner_denial_still_blocks_choice() -> None:
    """现任明确表示自己无权时，不能交付签字选择。"""
    for denial in ("黄雨无权决定青禾社的桌布。", "黄雨，无权决定青禾社的桌布。"):
        rows = {"grant": GRANT, "denial": denial, "choice": CHOICE}
        assert decide(QUERY, rows) == ()


def test_explicit_current_revocation_still_blocks_choice() -> None:
    """指向现任的明确撤权仍使结果留空。"""
    rows = {
        "grant": GRANT,
        "choice": CHOICE,
        "revocation": "青禾社的桌布撤销黄雨的签字权。",
    }
    assert decide(QUERY, rows) == ()


def test_scoped_revocation_before_grant_still_blocks_choice() -> None:
    """事项级的明确撤权不会被后续旧授权覆盖。"""
    rows = {
        "revocation": "青禾社的桌布签字权已撤销。",
        "grant": GRANT,
        "choice": CHOICE,
    }
    assert decide(QUERY, rows) == ()


@pytest.mark.parametrize("before_grant", [True, False])
def test_longer_english_name_does_not_match_owner(before_grant: bool) -> None:
    """英文人名也必须按完整词界匹配。"""
    query = "Check the arch design for Ice Bay. Give the authorization rule and decision."
    rows = {
        "dissent": "Peter no longer holds authority over the arch design for Ice Bay.",
        "grant": "Only Pete may decide the arch design for Ice Bay.",
        "choice": "Pete signed off on circles as the arch design for Ice Bay.",
    }
    if not before_grant:
        rows = {"grant": rows["grant"], "dissent": rows["dissent"], "choice": rows["choice"]}
    assert decide(query, rows) == ("grant", "choice")
