"""自述有效期: 原文行自己写明「适用到哪一天为止」时, 窗口已过不再作现状 (06 的 D6).

事实索引只收录几种固定句式, ``X is valid from … until …`` 这类续期表述进不了
``temporal_facts``, 闸门原先无从核对。这里验证文法本身、检索交付、历史回看、
统一核验接口与 HTTP 入口一致, 以及带日期的过去事件不受影响。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import CodingMemoryValidationError, SearchPolicy
from dmsa.memory.kernel.support_validity import Validity, in_window, validity_window
from tests.support_state_support import bodies, client, http_add, http_find, node_for

OLD = "My gym membership is valid from 2020-01-01 until 2024-12-31."
NEW = "My gym membership is valid from 2026-03-01 until 2027-03-01."
QUERY = "When does my gym membership expire?"
POLICY_WINDOW = "The employee policy is valid until 2024-12-31."
CANCELLATION = "The employee policy was cancelled last week."
OMITTED = "[no longer current: line omitted]"


def memory(path: Path, **switches: int) -> CodingMemory:
    """在临时目录建库; 只打开给定的分项开关."""
    return CodingMemory(path, policy=SearchPolicy(**switches))


def renewal(path: Path, **switches: int) -> CodingMemory:
    """续期语料: 旧期限一行, 新期限一行."""
    mem = memory(path, **switches)
    for request, text in (("old", OLD), ("new", NEW)):
        mem.add(request, "u", "s", [SourceMessage("user", text)])
    return mem


def served(mem: CodingMemory, query: str = QUERY, **extra: object) -> list[str]:
    """走内部检索入口, 返回正文."""
    return bodies(mem.search(query, "u", 5, **extra))  # type: ignore[arg-type]


def test_validity_window_grammar() -> None:
    """正常路径: 英文与中文的自述有效期写法返回起止日 (左闭右开)."""
    assert validity_window(OLD) == Validity("2020-01-01", "2024-12-31")
    assert validity_window("The old tariff applies until 2025-02-28.") == Validity(
        "", "2025-02-28"
    )
    assert validity_window("The coupon is valid through 2026-1-5.") == Validity(
        "", "2026-01-05"
    )
    assert validity_window(
        "The new rule is effective from 2024-03-01 until 2025-03-01."
    ) == Validity("2024-03-01", "2025-03-01")
    assert validity_window("The regulation takes effect from 2024-07-01.") == Validity(
        "2024-07-01", ""
    )
    assert validity_window("会员资格有效期自 2020-01-01 至 2024-12-31。") == Validity(
        "2020-01-01", "2024-12-31"
    )
    assert validity_window("签证有效期至 2025 年 2 月 28 日。") == Validity("", "2025-02-28")
    assert validity_window("本规定自 2020年1月1日 起至 2024年12月31日 止有效。") == Validity(
        "2020-01-01", "2024-12-31"
    )
    assert validity_window("本通知至 2024-12-31 止适用。") == Validity("", "2024-12-31")
    assert in_window(Validity("2026-03-01", "2027-03-01"), "2026-12-15")
    assert not in_window(Validity("", "2026-12-15"), "2026-12-15")


def test_lines_that_are_not_self_validity() -> None:
    """边界: 带日期的过去事件、假设句、价格窗口、代码行与非法日期都不是有效期."""
    for text in (
        "I was in Tokyo from 2020-01-01 until 2020-02-01.",
        "The conference runs from 2024-03-01 until 2024-03-05.",
        "If the pass was valid until 2024-12-31, we could reuse it.",
        "My gym membership costs 20 per month from 2020-01-01 until 2024-12-31.",
        "Alice lives in Paris from 2020-01-01 until 2024-06-01.",
        "expires = '2024-12-31'",
        "The pass is valid until 2024-13-45.",
        "自 2020-01-01 起至 2020-02-01 止在东京出差。",
        "The membership is valid for seniors until 2024-12-31.",
        "No dates in this line at all.",
    ):
        assert validity_window(text) is None, text


def test_expired_window_is_not_delivered_as_current(tmp_path: Path) -> None:
    """正常路径 / 异常路径对照: 开关关闭时两行都交付; 打开后只有新期限作现状."""
    off = renewal(tmp_path / "off")
    on = renewal(tmp_path / "on", support_state=1)

    assert sorted(served(off)) == sorted((OLD, NEW))
    assert served(on) == [NEW]
    off.close()
    on.close()


def test_historical_view_sees_the_window_in_force_then(tmp_path: Path) -> None:
    """边界: 有效日落在旧窗口内时交付旧行、不交付尚未开始的行; 之后只剩新行."""
    mem = renewal(tmp_path / "a", support_state=1)

    assert served(mem, valid_at="2022-06-01") == [OLD]
    assert served(mem, valid_at="2026-06-01") == [NEW]
    # 两段窗口之间: 旧的已过, 新的未开始。
    assert served(mem, valid_at="2025-06-01") == []
    mem.close()


def test_window_end_is_exclusive(tmp_path: Path) -> None:
    """边界: 截止日当天已不在有效期内 (与事实索引同一口径), 前一天仍在."""
    mem = memory(tmp_path / "a", support_state=1)
    mem.add("coupon", "u", "s", [SourceMessage("user", "The coupon is valid until 2026-12-15.")])

    assert served(mem, "When does the coupon expire?", valid_at="2026-12-14")
    assert served(mem, "When does the coupon expire?", valid_at="2026-12-15") == []
    mem.close()


def test_future_window_is_not_current_yet(tmp_path: Path) -> None:
    """边界: 尚未开始的窗口不作现状; 日期不合法时拒绝回答, 不猜."""
    mem = memory(tmp_path / "a", support_state=1)
    mem.add("rule", "u", "s", [SourceMessage("user", "The new rule takes effect from 2027-01-01.")])

    assert served(mem, "When does the new rule take effect?", valid_at="2026-12-15") == []
    assert served(mem, "When does the new rule take effect?", valid_at="2027-01-01")
    with pytest.raises(CodingMemoryValidationError):
        served(mem, "When does the new rule take effect?", valid_at="2027-02-30")
    mem.close()


def test_only_the_expired_line_leaves_the_chunk(tmp_path: Path) -> None:
    """正常路径: 一条切片里只有过期的那一行离开, 其余行逐字保留."""
    note = "Gym hours are six to ten on weekdays."
    locker = "Lockers need a padlock."
    mem = memory(tmp_path / "a", support_state=1)
    mem.add("mixed", "u", "s", [SourceMessage("user", "\n".join((note, OLD, locker)))])

    (body,) = served(mem, "gym padlock hours")

    assert note in body
    assert locker in body
    assert "2020-01-01 until 2024-12-31" not in body
    assert OMITTED in body
    mem.close()


def test_expired_line_at_the_top_narrows_the_span(tmp_path: Path) -> None:
    """边界: 过期行在头部时收窄为余下行的子区间, 来源头区间与正文同步改写."""
    mem = memory(tmp_path / "a", support_state=1)
    mem.add("a", "u", "s", [SourceMessage("user", "\n".join((OLD, "Bring your own towel.")))])

    (hit,) = mem.search("towel gym", "u", 5)

    assert hit.content.endswith("Bring your own towel.")
    assert "chars=0:" not in hit.content
    assert "2024-12-31" not in hit.content
    mem.close()


def test_cancelled_subject_is_reported_before_the_window(tmp_path: Path) -> None:
    """主体已被取消时仍报「已取消」并指向状态行: 它比窗口更具体."""
    mem = memory(tmp_path / "a", support_state=1)
    mem.add("policy", "u", "s", [SourceMessage("user", POLICY_WINDOW)])
    mem.add("cancel", "u", "s", [SourceMessage("user", CANCELLATION)])
    policy = node_for(mem, "policy", POLICY_WINDOW)
    status = node_for(mem, "cancel", CANCELLATION)

    verdict = mem.resolve_support("u", [policy])[policy]

    assert verdict.state.value == "withdrawn"
    assert verdict.reason == "revoked"
    assert verdict.current is False
    assert verdict.successors == (status,)
    mem.close()


def test_unified_api_matches_the_search_paths(tmp_path: Path) -> None:
    """多条路径一致: 统一核验接口、内部检索与 HTTP 入口对旧行给出同一个结论."""
    mem = renewal(tmp_path / "a", support_state=1)
    http = client(mem)
    http_add(http, "h-old", OLD, user="h")
    http_add(http, "h-new", NEW, user="h")
    old = node_for(mem, "old", OLD)
    new = node_for(mem, "new", NEW)

    verdicts = mem.resolve_support("u", [old, new], valid_at="2026-12-15")

    assert verdicts[old].state.value == "withdrawn"
    assert verdicts[old].reason == "outside_validity"
    assert verdicts[old].visible is True
    assert verdicts[new].current is True
    assert http_find(http, QUERY, user="h", top_k=5) == [NEW]
    assert served(mem, QUERY, valid_at="2026-12-15") == [NEW]
    mem.close()


def test_dated_chunks_without_a_window_are_left_alone(tmp_path: Path) -> None:
    """边界: 候选切片带日期样记号但没有自述有效期时, 开关打开前后交付完全相同."""
    texts = (
        "I was in Tokyo from 2020-01-01 until 2020-02-01.",
        "The release-2024-12-31 branch was deleted.",
        "Standup notes are kept in the wiki.",
    )
    delivered = []
    for switch in (0, 1):
        mem = memory(tmp_path / f"s{switch}", support_state=switch)
        for index, text in enumerate(texts):
            mem.add(f"m{index}", "u", "s", [SourceMessage("user", text)])
        delivered.append(served(mem, "tokyo release standup"))
        mem.close()

    assert sorted(delivered[0]) == sorted(texts)
    assert delivered[1] == delivered[0]
