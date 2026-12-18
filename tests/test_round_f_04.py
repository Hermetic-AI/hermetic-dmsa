"""独立期限分句的首末日、原文保留和业务隔离回归。"""

from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.effective_focus import decide, wants


@pytest.mark.parametrize(
    ("query", "body", "tail"),
    [
        (
            "岚谷码头的有效通知，附生效日。",
            "岚谷码头通知，渡船换到南栈桥；",
            "自2032-02-29起生效。",
        ),
        (
            "河口工坊关于新课程的公告，生效日期？",
            "河口工坊公告，新增木工课；",
            "从2032年2月29日起执行。",
        ),
        ("哪天开放展柜？", "开放展柜仅限周末；", "2032年2月29日开始实施。"),
        (
            "New policy for parcel labels",
            "Parcel labels must use blue ink; ",
            "effective from 29 February 2032 inclusive.",
        ),
        (
            "Which notice takes effect at the River Outpost?",
            "At the River Outpost, the gate has moved; ",
            "effective on 2032-02-29.",
        ),
        (
            "Find the notice in force at Sand Works about new equipment.",
            "At Sand Works, we now supply binoculars; ",
            "effective from Feb 29, 2032 inclusive.",
        ),
        ("Dock access", "Dock access is restricted to staff; ", "starting on February 29, 2032."),
    ],
)
def test_notice_start(query: str, body: str, tail: str) -> None:
    """首日之前明确拒答，生效后交付包含原始限制的唯一整行。"""
    rows = {"v": body + tail}
    assert decide(query, rows, day="2032-02-28") == ()
    assert decide(query, rows, day="2032-02-29") == ("v",)
    assert decide(query, rows, day="2032-03-01") == ("v",)
    assert not wants(query)
    assert decide(query, rows) is None


@pytest.mark.parametrize(
    ("query", "text"),
    [
        (
            "东篱书院。在哪儿自习？附临时安排的到期条件。",
            "东篱书院通知，阅览请去一楼；有效至2032-02-29当天结束。",
        ),
        ("山泉浴场限流", "山泉浴场限流五十人；截至2032年2月29日（含当日）。"),
        ("青湾渡口临时安排，注明有效期。", "青湾渡口通知，车辆走西门；有效期到2032年2月29日为止。"),
        (
            "Redwood Orchard. What can I take home? Include the temporary notice and expiry.",
            "At Redwood Orchard, a basket is provided; valid through February 29, 2032 inclusive.",
        ),
        ("Kayak hire", "Kayak hire requires a deposit; valid until 2032-02-29 inclusive."),
        ("Locker rental", "Locker rental is free; valid through 2032-02-29."),
    ],
)
def test_notice_expiry(query: str, text: str) -> None:
    """末日当天有效，过期当天阻断回退。"""
    rows = {"v": text}
    assert decide(query, rows, day="2032-02-28") == ("v",)
    assert decide(query, rows, day="2032-02-29") == ("v",)
    assert decide(query, rows, day="2032-03-01") == ()


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("花房开放", "花房开放需登记；生效日为2032-02-29的班车规则另附。"),
        ("Boat rentals", "Boat rentals require ID; valid from 2032-02-29, parking costs more."),
        ("花房开放", "花房开放需登记；自2032-02-29起停车改为收费。"),
        ("花房开放", "花房开放需登记；花展自2032-02-29起生效。"),
        ("展柜租用", "展柜租用免费；寄存收费；自2032-02-29起生效。"),
        ("草坪修剪", "未批准的草案：草坪修剪须预约；有效至2032-02-29当天结束。"),
        ("Gallery passes", "Gallery passes are free; effective from 2032-02-29 parking is paid."),
        ("Gallery passes", "Gallery passes are free; permits valid through 2032-02-29."),
        (
            "Gallery passes",
            "Gallery passes are free; parking costs ten euros; effective from 2032-02-29.",
        ),
        (
            "Gallery passes",
            "Gallery passes are free; effective from 2032-02-29, shuttle fares double.",
        ),
    ],
)
def test_no_splice(query: str, text: str) -> None:
    """只把纯时间分句挂回紧邻业务，其他事项、普通事件和撤回不可借用。"""
    assert decide(query, {"v": text}, day="2032-02-29") is None


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("岭南学堂的校服价格是多少？", "岭南学堂通知，阅览室搬到东侧；自2032-02-29起生效。"),
        ("查青湖渔场的有效通知，附生效日。", "白湖渔场通知，渡船改走北线；自2032-02-29起生效。"),
        (
            "What is the rent at Maple House?",
            "At Maple House, the cafe opens early; effective from 2032-02-29.",
        ),
        (
            "Find the effective notice at the Cedar Farm.",
            "At the Cedar Hall, a new entrance opens; effective from 2032-02-29.",
        ),
        ("How high is the tower?", "At the tower, parking is free; valid through 2032-02-29."),
        (
            "Which notice is in effect?",
            "At Clover Depot, parking is free; effective from 2032-02-29.",
        ),
    ],
)
def test_other_query(query: str, text: str) -> None:
    """仅地点相似或仅有通用日期字样时不接管。"""
    assert decide(query, {"v": text}, day="2032-02-29") is None


def test_same_publisher() -> None:
    """同一发布者存在不同事项时，不能仅凭署名按最近日期挑选。"""
    rows = {
        "a": "松泉果园通知，采摘改在东区；自2032年2月27日起生效。",
        "b": "松泉果园通知，自行车请停南门；自2032年2月28日起生效。",
    }
    assert decide("松泉果园的有效通知", rows, day="2032-02-29") == ()
    assert decide("松泉果园关于采摘的有效通知", rows, day="2032-02-29") == ("a",)
    assert decide("松泉果园的有效票价通知", rows, day="2032-02-29") is None


def test_explicit_exclusion() -> None:
    """明确排除当天及相邻空档不可改为闭区间。"""
    rows = {"x": "客房预订先付定金；有效至2032-02-29（不含当日）。"}
    assert decide("客房预订", rows, day="2032-02-28") == ("x",)
    assert decide("2032年2月29日客房预订", rows) == ()
    rows = {"x": "Firewood delivery is free; valid until 2032-02-29."}
    assert decide("Firewood delivery on February 29, 2032", rows) == ()


@pytest.mark.parametrize(
    ("query", "text", "outside"),
    [
        (
            "南门工坊现行通知，请给出生效日。",
            "南门工坊通知，材料只限会员领取；自2032-02-29起生效。",
            "2032-02-28",
        ),
        (
            "At North Station, which temporary notice applies? Include expiry.",
            "At North Station, only cardholders may borrow maps; "
            "valid through 2032-02-29 inclusive.",
            "2032-03-01",
        ),
    ],
)
def test_actual_row(tmp_path: Path, query: str, text: str, outside: str) -> None:
    """本地 SDK 交付整条通知，跨用户、超出时间和预算不足均为空。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1
    )
    mem = CodingMemory(tmp_path / "notices", policy=policy)
    try:
        mem.add("r", "owner", "s", [SourceMessage("user", text)])
        hits = mem.search(query, "owner", 1, valid_at="2032-02-29")
        assert [hit.content.partition("\n")[2] for hit in hits] == [text]
        assert not mem.search(query, "owner", 1, valid_at=outside)
        assert not mem.search(query, "other", 1, valid_at="2032-02-29")
        assert not mem.search(
            query, "owner", 1, valid_at="2032-02-29", policy=replace(policy, max_tokens=1)
        )
    finally:
        mem.close()
