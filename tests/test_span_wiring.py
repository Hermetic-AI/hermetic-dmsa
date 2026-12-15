"""原文证据定位开关的接线: 长切片按查询定位目标句与必要限定.

04 的定位、消歧与预算装配是它自己的算法 (见 tests/test_source_span.py 等); 这里只验证
接线: 片长超过单片预算的证据才定位、只认完整定位、来源头区间与正文同步改写且正文逐字
等于原文、闸门已经收窄过的证据不再定位、开关关闭时行为不变。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import dmsa.memory.kernel.support_locate as module
from dmsa.memory import CodingMemory
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_locate import _anchor, locate_rewrites
from dmsa.memory.kernel.support_policy_gate import prepare_rows
from tests.support_state_support import add

TARGET = "第四条　北京四月住宿标准为 650 元，仅四月有效。"
NEGATION = "试用期人员不适用。"
OVERSEAS = "第八条　海外员工住宿标准为 650 元。"
QUERY = "北京 四月 住宿 650 元"
NOTICE = (
    "关于调整差旅住宿标准的通知\n\n"
    "一、国内标准\n"
    "第一条　国内员工出差住宿上限为 500 元，自四月一日起执行。\n"
    "第二条　机票按实际经济舱票价报销。\n"
    "第三条　北京市内交通凭票据实报销。\n" + TARGET + "\n" + NEGATION + "\n"
    "第五条　报销材料需在次月十日前提交。\n"
    "第六条　出差审批由部门负责人签批。\n"
    "第七条　住宿发票须开具公司抬头。\n\n"
    "二、海外标准\n" + OVERSEAS + "\n"
    "第九条　海外机票按经济舱报销。\n"
    "第十条　海外出差须提前一周报备。\n"
    "五月起不再执行本通知。\n"
)
APPENDIX = (
    "\n三、附则\n"
    "第十一条　本通知由财务部负责解释。\n"
    "第十二条　以往规定与本通知不一致的，以本通知为准。\n"
    "第十三条　出差期间的餐饮补助按每人每天一百元标准执行，凭发票报销。\n"
    "第十四条　市内交通费在限额内据实报销，超出部分由个人承担。\n"
    "第十五条　住宿费用超标的部分需要提前申请，未经批准的不予报销。\n"
    "第十六条　参加会议的注册费凭通知与发票一并报销。\n"
    "第十七条　出差期间的保险费用由公司统一购买，个人不另行报销。\n"
    "第十八条　加班餐费按实际发生额报销，需附加班审批单。\n"
    "第十九条　培训期间的住宿与交通参照出差标准执行。\n"
    "第二十条　本办法自发布之日起施行，解释权归财务部。\n"
    "第二十一条　因私事延长出差天数的费用由个人自行承担。\n"
    "第二十二条　出差期间的通讯费在限额内据实报销。\n"
    "第二十三条　随行车辆的燃油费与过路费凭票据报销。\n"
    "第二十四条　出差归来后应在五个工作日内提交报销单据。\n"
    "第二十五条　逾期未报销的单据需说明原因并经审批。\n"
    "第二十六条　跨年度的报销单据按所属年度的标准执行。\n"
)


def notice(path: Path, text: str, **switches: int) -> tuple[CodingMemory, str]:
    """写入一份通知并检索, 返回 (库, 第一条返回的正文)."""
    mem = CodingMemory(path, policy=SearchPolicy(**switches))
    add(mem, "notice", text)
    hits = mem.search(QUERY, "u", 3)
    assert len(hits) == 1
    return mem, hits[0].content


def body(content: str) -> str:
    """返回证据包正文 (来源头之后的部分)."""
    return content.partition("\n")[2]


def test_long_chunk_is_narrowed_to_the_target_with_qualifiers(tmp_path: Path) -> None:
    """正常路径: 片长超过单片预算时收窄到目标句与必要限定, 来源头区间同步改写."""
    text = NOTICE + APPENDIX
    assert len(text) > module.SPAN_CHARS
    _off, full = notice(tmp_path / "off", text)
    mem, located = notice(tmp_path / "on", text, source_span=1)

    span = re.search(r"chars=(\d+):(\d+)", located)
    assert span is not None
    start, end = (int(part) for part in span.groups())
    shrunk = body(located)
    assert shrunk == text[start:end]
    assert body(full) == text
    assert len(shrunk) < len(body(full))
    for required in (TARGET, NEGATION, "一、国内标准", "500 元"):
        assert required in shrunk
    assert OVERSEAS not in shrunk
    mem.close()


def test_short_chunk_is_left_alone(tmp_path: Path) -> None:
    """边界: 片长不超过单片预算时不定位, 开关开关前后交付完全相同."""
    assert len(NOTICE) < module.SPAN_CHARS
    _off, before = notice(tmp_path / "off", NOTICE)
    mem, after = notice(tmp_path / "on", NOTICE, source_span=1)

    assert after == before
    assert body(after) == NOTICE
    mem.close()


def test_anchor_is_the_sentence_best_matching_the_query() -> None:
    """正常路径 / 边界: 锚点是与查询最相关的一句; 只有一句或没有一句沾到查询词时不安锚点."""
    assert _anchor(NOTICE, QUERY) == TARGET
    assert _anchor(NOTICE, "完全无关的问法") == ""
    assert _anchor("只有一句话。", QUERY) == ""


def test_incomplete_location_keeps_the_whole_chunk(tmp_path: Path) -> None:
    """边界: 预算装不下全部必要限定 (定位不完整) 时不改写 —— 宁可交付整片, 也不截掉限定语."""
    mem = CodingMemory(tmp_path / "a", policy=SearchPolicy(source_span=1))
    add(mem, "notice", NOTICE)
    rows = {"notice": {"text": NOTICE}}

    with pytest.MonkeyPatch.context() as patched:
        # 目标句刚好装下、否定语装不下: 定位不完整, 不改写。
        patched.setattr(module, "SPAN_CHARS", len(TARGET) + 2)
        assert locate_rewrites(mem.store.db, "u", rows, QUERY, known_rev=None) == {}
    mem.close()


def test_complete_location_is_reported_with_chunk_relative_offsets(tmp_path: Path) -> None:
    """正常路径: 定位完整时给出相对片正文的区间与新正文, 正文逐字等于原文的对应区间."""
    mem = CodingMemory(tmp_path / "a")
    add(mem, "notice", NOTICE)
    rows = {"notice": {"text": NOTICE}}

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(module, "SPAN_CHARS", 120)
        found = locate_rewrites(mem.store.db, "u", rows, QUERY, known_rev=None)

    start, end, excerpt = found["notice"]
    assert excerpt == NOTICE[start:end]
    assert TARGET in excerpt
    assert NEGATION in excerpt
    assert OVERSEAS not in excerpt
    skipped = locate_rewrites(
        mem.store.db, "u", rows, QUERY, known_rev=None, skip=frozenset({"notice"})
    )
    assert skipped == {}
    mem.close()


def test_prepare_rows_applies_gate_then_location(tmp_path: Path) -> None:
    """边界: 闸门收窄过的证据不再定位 (区间按闸门的结果改写); 没有收窄时按定位改写."""
    policy = SearchPolicy(source_span=1, support_state=1)
    long_text = NOTICE + APPENDIX
    mem = CodingMemory(tmp_path / "a", policy=policy)
    add(mem, "notice", long_text)
    stored = mem.store.db.execute(
        "SELECT id,start,end,text FROM chunks WHERE user_id='u'"
    ).fetchall()
    base = int(stored[0]["start"])
    chunk = str(stored[0]["id"])
    trimmed = prepare_rows(
        mem.store.db,
        "u",
        stored,
        GateResult(rewrites={chunk: (2, 6, "te t")}),
        policy=policy,
        query=QUERY,
        known_rev=None,
    )[chunk]
    located = prepare_rows(
        mem.store.db, "u", stored, GateResult(), policy=policy, query=QUERY, known_rev=None
    )[chunk]

    assert (trimmed["start"], trimmed["end"], trimmed["text"]) == (base + 2, base + 6, "te t")
    assert located["text"] == long_text[located["start"] - base : located["end"] - base]
    assert len(located["text"]) < len(long_text)
    assert prepare_rows(
        mem.store.db, "u", stored, GateResult(), policy=SearchPolicy(), query=QUERY, known_rev=None
    )[str(stored[0]["id"])]["text"] == long_text
    mem.close()


def test_switches_are_independent_of_the_support_rules(tmp_path: Path) -> None:
    """边界: 只开定位开关 (不开证据状态 / 条件化更新) 时定位照常生效, 不读 05 的任何规则."""
    _mem, located = notice(tmp_path / "on", NOTICE + APPENDIX, source_span=1)

    assert len(body(located)) < len(NOTICE + APPENDIX)
    assert TARGET in body(located)
