"""单条原文的主题与凭据核对。使用自造问题，不调用排序、授权或组装。"""

import pytest

from dmsa.memory.kernel.evidence_groups import relevant
from dmsa.memory.kernel.evidence_text import answer_facets
from dmsa.memory.kernel.relevance_intent import scoped_match
from dmsa.memory.kernel.support_spec_lexicon import query_specs


def _accept(query: str, line: str) -> bool:
    """按共享过滤器的实际参数构造单行判断。"""
    specs = query_specs(query)
    assert specs
    return relevant({"text": line}, query, answer_facets(line, specs, query), specs)


_DATE_ZH = "远岚园的日票售价那天是什么标准？请保留时间条款。当天没有有效记录就留空。"
_DATE_EN = (
    "Look up the guest limit at Fern House for that day and keep the date clause. "
    "Return nothing if no record applies."
)
_HISTORY = "Pull the entry for the wire allowance for Glen Studio. First edition only."
_SIGN = "请查春台剧社的服装方案。只引签批规则和正式签字的定案，别带讨论稿。没签字定案就全部留空。"
_SIGN_EN = (
    "Find the menu for Willow House. Quote the signing rule and the signed decision only. "
    "Exclude proposals. Leave blank without a signed decision."
)


@pytest.mark.parametrize(
    ("query", "line"),
    [
        (_DATE_ZH, "远岚园的日票售价为31元，首个有效日为2030-03-02。"),
        (
            "请查远岚园的日票售价当天的标准，附上日期限制。无有效记录请留空。",
            "远岚园的日票售价为31元，自2030年3月2日起生效。",
        ),
        (_DATE_EN, "The guest limit at Fern House is 20 visitors (ends on 2030-04-15)."),
        (
            "What was the applicable price for the red kit at Ash Depot that day? "
            "Include the date condition. Leave blank if missing.",
            "The price for the red kit at Ash Depot is 41 francs (last valid day is 2031-02-02).",
        ),
        (
            "Retrieve the cable length at West Pier on the specified date with the time condition. "
            "Return nothing if no record applies.",
            "The cable length at West Pier is 73 cm, effective from 2031-02-03.",
        ),
        (_HISTORY, "We set the wire allowance for Glen Studio at 28 metres."),
        (
            "What did we settle on for the entry fee at Fern House? Quote the record. "
            "First edition only.",
            "The entry fee at Fern House is 18 euros.",
        ),
        (
            "Show the original entry for the daily quota at Moss Yard. Original version only.",
            "The daily quota at Moss Yard is 58 bags.",
        ),
        (_SIGN, "春台剧社的服装方案，最终决定必须由乐雯签发。"),
        (_SIGN, "乐雯已签字确认，春台剧社的服装方案选用长袍。"),
        (
            "查询春台剧社的服装方案。仅提供签署规则和已签署的决定。未签署则留空。",
            "春台剧社的服装方案，只有乐雯签署才有效。",
        ),
        (_SIGN_EN, "For the menu for Willow House, an approval requires the signature of Erin."),
        (_SIGN_EN, "Erin signed the final selection of curry for the menu for Willow House."),
    ],
)
def test_direct_support(query: str, line: str) -> None:
    """完整主体、字段与请求的凭据同句出现，输出指令无需逐字出现在原文中。"""
    assert scoped_match(query, line) is not False
    assert _accept(query, line)


@pytest.mark.parametrize(
    ("query", "line"),
    [
        (_DATE_ZH, "新远岚园的日票售价为30元，首个有效日为2030-03-02。"),
        (_DATE_ZH, "远岚园的夜票售价为30元，首个有效日为2030-03-02。"),
        (_DATE_ZH, "远岚园的日票售价未确定，首个有效日为2030-03-02。"),
        (_DATE_ZH, "远岚园的日票售价为31元。夜票于2030-03-02生效。"),
        (_DATE_ZH, "远岚园的日票售价为31元，归档日期为2030-03-02。"),
        (_DATE_EN, "The guest limit at Fern House East is 20 visitors (ends on 2030-04-15)."),
        (_DATE_EN, "The parking limit at Fern House is 20 cars (ends on 2030-04-15)."),
        (_DATE_EN, "The guest limit at Fern House is pending (ends on 2030-04-15)."),
        (_DATE_EN, "The guest limit at Fern House is 20 visitors."),
        (_DATE_EN, "The guest limit at Fern House is 20 visitors (ends on 2030-02-30)."),
        (_DATE_EN, "The guest limit at Fern House is recorded. Parking ends on 2030-04-15."),
        (_HISTORY, "We set the wire allowance for Glen Studio West at 28 metres."),
        (_HISTORY, "We set the cable allowance for Glen Studio at 28 metres."),
        (_HISTORY, "Revised entry: the wire allowance for Glen Studio is 30 metres."),
        (_HISTORY, "The wire allowance for Glen Studio is unknown. Cable is 30 metres."),
        (_SIGN, "春台剧社的服装方案，大家提议穿长袍，还没人签字。"),
        (_SIGN, "春台剧社的服装方案初稿，乐雯已签字确认。"),
        (_SIGN, "乐雯已签字确认，春台剧社的灯光方案选用蓝色。"),
        (_SIGN, "春台剧社的服装方案选用长袍。乐雯已签字确认其他决定。"),
        (_SIGN_EN, "Erin proposed curry for the menu for Willow House but never signed."),
        (_SIGN_EN, "For the menu for Willow House West, only Erin may sign."),
        (_SIGN_EN, "The menu for Willow House remains unsigned."),
    ],
)
def test_bad_neighbor(query: str, line: str) -> None:
    """不同机构、不同属性、待定、无日期约束或无签字的记录都不能借用。"""
    assert not _accept(query, line)


@pytest.mark.parametrize(
    ("query", "line"),
    [
        ("账本上春台的装台时长怎么写的？只取第一版。", "我确认春台的装台时长为40分钟。"),
        (
            "What does the record say about the day pass price at River Lodge? "
            "Original edition only.",
            "We agreed on 15 pounds for the day pass price at River Lodge.",
        ),
        (
            "Quote the bus fare at Lily Gate for that day. Include the date restriction. "
            "If absent leave blank.",
            "The bus fare at Lily Gate is 4 dollars until 2032-04-20.",
        ),
    ],
)
def test_other_wording(query: str, line: str) -> None:
    """保留原先可匹配的历史问法及不同的缺证指令。"""
    assert _accept(query, line)


@pytest.mark.parametrize(
    ("query", "line"),
    [
        (_DATE_EN, "The guest limit at Fern House is 20 visitors, parking ends on 2030-04-15."),
        (_DATE_EN, "The guest limit at Fern House is 20 visitors.\nParking ends on 2030-04-15."),
        (_DATE_EN, "The guest limit at Fern House is 20 visitors (archive date 2030-04-15)."),
        (_DATE_ZH, "远岚园的日票售价为31元，夜票自2030-03-02起生效。"),
        (_DATE_ZH, "远岚园的日票售价为31元，2029-10-08修订，生效日期另行通知。"),
        (_DATE_ZH, "远岚园的日票售价为31元，2030-03-02生效。仅供讨论。"),
        (_SIGN, "春台剧社的服装方案选用长袍，另一份文件已经签字确认。"),
        (_SIGN, "春台剧社的服装方案尚待签字确认。"),
        (_SIGN_EN, "Erin might have signed the final choice for the menu for Willow House."),
        (_HISTORY, "The old wire allowance for Glen Studio is 18 metres."),
        (_HISTORY, "The wire allowance for Glen Studio is 18 metres (version 2)."),
        (
            _HISTORY.replace("First", "Adults only. First"),
            "We set the wire allowance for Glen Studio at 28 metres.",
        ),
        (
            _DATE_ZH.replace("请保留", "仅限学生。请保留"),
            "远岚园的日票售价为31元，首个有效日为2030-03-02。",
        ),
        (_SIGN.replace("只引", "仅限红组。只引"), "春台剧社的服装方案，最终决定必须由乐雯签发。"),
    ],
)
def test_no_borrowing(query: str, line: str) -> None:
    """其他业务的日期、未成立决定和额外人群限制不能视作输出形式。"""
    assert not _accept(query, line)


@pytest.mark.parametrize(
    ("query", "answer", "other"),
    [
        (
            "What powers the heater? If no record applies, return nothing.",
            "The heater runs on gas.",
            "The heater consumes five watts.",
        ),
        (
            "What powers the heater? Leave blank if no evidence is available.",
            "The heater runs on gas.",
            "The heater consumes five watts.",
        ),
        ("只取早班的登记部门，当天没有有效记录就留空。", "早班文控部登记。", "晚班文控部登记。"),
        ("只取早班的登记部门，若查无记录，请留空。", "早班文控部登记。", "早班文控部接待。"),
        ("只取早班的登记部门，如无可靠依据则返回空。", "早班文控部登记。", "早班文控部休息。"),
    ],
)
def test_conditional_empty(query: str, answer: str, other: str) -> None:
    """缺证条件只是输出指令，仍要核对业务主体和直接谓词。"""
    assert _accept(query, answer)
    assert not _accept(query, other)


@pytest.mark.parametrize(
    ("query", "line"),
    [
        ("请查雪荷村的晚餐费用。只取第一版。", "最后一版通知已签发。雪荷村的晚餐费用为35元。"),
        (_HISTORY, "Third edition: the wire allowance for Glen Studio is 42 metres."),
        (
            _DATE_EN.replace("Return nothing", "Only for adults. Return nothing"),
            "The guest limit at Fern House is 20 visitors (ends on 2030-04-15).",
        ),
        (
            _DATE_EN.replace("Return nothing", "Exclude members. Return nothing"),
            "The guest limit at Fern House is 20 members (ends on 2030-04-15).",
        ),
        (_DATE_EN, "The guest limit at Fern House is 20 visitors. A rule ends on 2030-04-15."),
        (_SIGN, "春台剧社的服装方案还未定，后续必须签字。"),
        (_SIGN_EN, "Erin may have signed the final choice of curry for the menu for Willow House."),
    ],
)
def test_explicit_limit(query: str, line: str) -> None:
    """原版与修订、人员范围和未完成签署均不得混用。"""
    assert not _accept(query, line)
