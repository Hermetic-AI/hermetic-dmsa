"""受托决定和明示恢复的独立双语测试。"""

import pytest

from dmsa.memory.kernel.delegation_focus import decide, wants

EN = "For the cargo label, show my delegation and the final selection."
AUTH = "I appoint Vera to pick the cargo label."
PICK = "Vera picked violet for the cargo label."
ALT = "My default for the cargo label is gray."
RULE = " Withdrawal restores my default."
STOP = "I revoke Vera's authority over the cargo label."
CN = "关于分站徽章，请列我的委托和决定。"
GIVE = "我委托莫舟挑选分站徽章。"
PLAN = "莫舟选定的分站徽章是星形。"
BACK = "我的默认方案为分站徽章采用圆形。"
RESTORE = "解除委托后恢复默认方案。"
CANCEL = "我取消莫舟对分站徽章的选择权。"


@pytest.mark.parametrize(
    ("q", "grant", "pick", "bad"),
    [
        (
            EN,
            AUTH,
            PICK,
            [
                "Vera Lynn selected green for the cargo label.",
                "Vera picked gold for the cargo label size.",
                "I appoint Enzo to pick the cargo label size.",
                "Vera suggests yellow for the cargo label.",
            ],
        ),
        (
            CN,
            GIVE,
            PLAN,
            [
                "莫舟东选定的分站徽章是三角形。",
                "莫舟选定的分站徽章底色为青色。",
                "我委托秦远挑选主站徽章。",
                "莫舟提议分站徽章用树形。",
            ],
        ),
    ],
)
def test_exact(q: str, grant: str, pick: str, bad: list[str]) -> None:
    """只有事项与受托人都吻合的实质决定可交付。"""
    assert wants(q)
    noise = {str(i): v for i, v in enumerate(bad)}
    assert decide(q, {"a": grant, "p": pick, **noise}) == ("a", "p")
    assert decide(q, {"a": grant, **noise}) == ()
    assert decide(q, {"p": pick, **noise}) == ()
    assert decide(q, {"p": pick, "a": grant}) == ()


@pytest.mark.parametrize(
    ("q", "grant", "pick", "default", "rule", "notice"),
    [(EN, AUTH, PICK, ALT, RULE, STOP), (CN, GIVE, PLAN, BACK, RESTORE, CANCEL)],
)
def test_fallback(q: str, grant: str, pick: str, default: str, rule: str, notice: str) -> None:
    """只有有效通知和明示恢复约定能启用同一事项的保底。"""
    rows = {"d": default, "a": grant, "p": pick, "r": notice}
    assert decide(q, rows) == ()
    rows["a"] = grant + rule
    assert decide(q, rows) == ("r", "d")
    assert decide(q, {**rows, "late": pick}) == ("r", "d")
    assert decide(q, {**rows, "new": grant}) == ()
    assert decide(q, {**rows, "new": grant, "newpick": pick}) == ("new", "newpick")
    del rows["d"]
    assert decide(q, rows) == ()


@pytest.mark.parametrize(
    "wrong", [STOP.replace("Vera", "Veranda"), STOP.replace("cargo", "parcel")]
)
def test_wrong_notice(wrong: str) -> None:
    """他人或其他项目的撤销不能取消本项目委托。"""
    assert decide(EN, {"a": AUTH + RULE, "p": PICK, "x": wrong, "d": ALT}) == ("a", "p")


def test_override() -> None:
    """换人后旧决定不得继续生效。"""
    rows = {"g": GIVE, "p": PLAN, "next": GIVE.replace("莫舟", "连云"), "late": PLAN}
    assert decide(CN, rows) == ()
    rows["new"] = PLAN.replace("莫舟", "连云")
    assert decide(CN, rows) == ("next", "new")


def test_no_restoration() -> None:
    """否定恢复或保底事项不符，均不回填。"""
    assert (
        decide(EN, {"d": ALT, "a": AUTH + " Withdrawal does not restore my default.", "r": STOP})
        == ()
    )
    assert decide(CN, {"d": BACK.replace("分站", "支线"), "a": GIVE + RESTORE, "r": CANCEL}) == ()


def test_time() -> None:
    """明确按时间查询的委托留给日期模块。"""
    q = "按指定日期查我的授权和选择。"
    assert not wants(q)
    assert decide(q, {"a": AUTH}) is None


def test_two_clause_notice() -> None:
    """主题和人名分处两个分句时，必须一起核对。"""
    rows = {"default": BACK, "grant": GIVE + RESTORE, "decision": PLAN}
    rows["other"] = "分站徽章的委托已终止，赵铭的决定作废。"
    assert decide(CN, rows) == ("grant", "decision")
    rows["stop"] = "分站徽章的委托已终止，莫舟的决定作废。"
    assert decide(CN, rows) == ("stop", "default")


def test_specific_delegate() -> None:
    """查询指定了受托人时，其他人的决定不能充当证据。"""
    q = "For the cargo label, show my delegation to Robin and the decision."
    assert decide(q, {"g": AUTH, "p": PICK}) == ()
