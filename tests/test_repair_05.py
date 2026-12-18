"""授权委派纯函数，正例与角色、主体、项目反例。"""

import pytest

from dmsa.memory.kernel.delegation_focus import decide, wants

CN = "我在青空项目的职位和权限是什么？"
EN = "What are my role and permissions for Project Elm?"
ASSIGN = "In project Elm, I am appointed as an auditor."
GRANT = "An auditor may inspect invoices."


@pytest.mark.parametrize(
    "q", [CN, EN, "我的角色可执行哪些操作？", "What is my duty and authority?", "我有权查账吗？"]
)
def test_intent(q: str) -> None:
    """权限意图在给定日期与未给日期时相同。"""
    assert wants(q)
    assert wants(q, day="2026-12-01")


@pytest.mark.parametrize(
    "q",
    [
        "",
        "我的工作地点？",
        "请介绍授权流程",
        "Who can publish?",
        "What is my friend's role and authority?",
        "我喜欢什么？",
    ],
)
def test_ordinary(q: str) -> None:
    """非本人授权问题不接管。"""
    assert not wants(q)
    assert decide(q, {"x": GRANT}) is None


@pytest.mark.parametrize("reverse", [True, False])
def test_scope(reverse: bool) -> None:
    """写入乱序也要按指派、授权输出，不能误连近名职务。"""
    rows = {
        "a": "我在青空项目担任复核员。",
        "b": "青空项目，复核员可以签收包裹。",
        "c": "深青空项目，复核员可以派送包裹。",
        "d": "高级复核员可以查看地址。",
        "e": "深青空项目，我担任司机。",
        "f": "青空项目，林某担任出纳。",
    }
    if reverse:
        rows = dict(reversed(rows.items()))
    assert decide(CN, rows) == ("a", "b")


def test_owner() -> None:
    """明确项目、本人和完整英文职位，隔离相似姓名与他人指派。"""
    rows = {
        "a": ASSIGN,
        "b": GRANT,
        "c": "A senior auditor can change invoices.",
        "d": "My role is planner in Project Elms.",
        "e": "Pat was assigned as planner.",
        "f": "In Project Elms, an auditor may send invoices.",
    }
    assert decide(EN, rows) == ("a", "b")
    assert decide(EN, {"x": rows["d"], "b": GRANT}) == ()
    assert decide(EN, {"a": ASSIGN, "c": rows["c"]}) == ()


@pytest.mark.parametrize(
    "v",
    [
        "An auditor cannot inspect invoices.",
        "An auditor may not inspect invoices.",
        "The auditor's permission was revoked.",
        "My role was revoked.",
        "I am no longer an auditor.",
    ],
)
def test_en_denial(v: str) -> None:
    """否定权限与撤职均不得沿用旧授权。"""
    assert decide(EN, {"a": ASSIGN, "b": GRANT, "c": v}) == ()


@pytest.mark.parametrize(
    "v",
    [
        "禁止复核员查账。",
        "复核员无权查账。",
        "复核员不能查账。",
        "复核员的授权已撤销。",
        "收回复核员的权限。",
        "我不再担任复核员。",
    ],
)
def test_denial(v: str) -> None:
    """中文负向状态优先。"""
    assert decide(CN, {"a": "我的身份为复核员。", "b": "复核员能查账。", "c": v}) == ()


@pytest.mark.parametrize(
    ("q", "text", "revocation"),
    [
        ("我有权查账吗？", "我获准查账。", "收回我的查账权限。"),
        (
            "Am I allowed to approve changes?",
            "I have permission to approve changes.",
            "My permission to approve changes was revoked.",
        ),
        ("我在青空项目的权限是什么？", "青空项目授权我借用工具。", "青空项目取消我的授权。"),
        (
            "What access was I granted?",
            "I was granted access to the inbox.",
            "My access was withdrawn.",
        ),
    ],
)
def test_direct(q: str, text: str, revocation: str) -> None:
    """直授与撤回只沿本人的时间顺序处理。"""
    assert decide(q, {"d": text}) == ("d",)
    assert decide(q, {"d": text, "r": revocation}) == ()
    assert decide(q, {"r": revocation, "n": text}) == ("n",)


def test_missing() -> None:
    """新角色无权限时不退回旧角色，不把相邻动作当成所问授权。"""
    assert decide(EN, {"a": ASSIGN, "b": GRANT, "c": "My role is buyer."}) == ()
    assert decide(EN, {"a": ASSIGN}) == ()
    assert decide(EN, {"b": GRANT}) == ()
    assert decide("我有权查账吗？", {"d": "我获准看报。"}) == ()
    assert decide(EN, {}) is None
    assert decide(CN, {"n": "今天阳光明媚。"}) is None


def test_noise_and_reassignment() -> None:
    """无关否定不影响当前指派，新指派可替换已解除的职位。"""
    rows = {"a": ASSIGN, "b": GRANT, "noise": "I am travelling next week.", "extra": "我不再喝茶。"}
    assert decide(EN, rows) == ("a", "b")
    rows["gone"] = "I am no longer an auditor."
    assert decide(EN, rows) == ()
    rows["new"] = "I was named inspector."
    rows["permit"] = "An inspector can open files."
    assert decide(EN, rows) == ("new", "permit")
    assert decide(EN, {"a": ASSIGN, "b": GRANT, "other": "Pat lost his license."}) == ("a", "b")
