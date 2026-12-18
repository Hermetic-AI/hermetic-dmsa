"""原文交付指令与业务查询分离的回归。"""

from __future__ import annotations

import pytest

from dmsa.memory.kernel.relevance_intent import scoped_match, subject_query
from dmsa.memory.kernel.verbatim_intent import clean_query


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (
            "霞叶沙龙。帮我找一下自己的选课记录。请逐条照录所需消息的完整原文，"
            "含所有限制和末尾标点。证据不全就全部留空。",
            "霞叶沙龙。帮我找一下自己的选课记录。",
        ),
        (
            "Wintergrape Exchange. Which seeds are on my own order? Quote each "
            "required entry verbatim in full, with restrictions and end punctuation. "
            "Send nothing if evidence is incomplete.",
            "Wintergrape Exchange. Which seeds are on my own order?",
        ),
        (
            "黄石小屋。钥匙在哪里领取？我要存档，所需原件请逐条照抄到最后一个标点，"
            "不能省略限制。缺一条就留白。",
            "黄石小屋。钥匙在哪里领取？",
        ),
        (
            "Amber Wharf. Where is the notice filed? For filing, copy each required entry "
            "exactly in full, including all conditions and final punctuation. "
            "Leave blank if evidence is incomplete.",
            "Amber Wharf. Where is the notice filed?",
        ),
        (
            "Keep only entries for visitors in July. Quote each message verbatim in full, "
            "including every condition and final punctuation. Return nothing if evidence "
            "is incomplete.",
            "Keep only entries for visitors in July.",
        ),
        (
            "Apply the signed decision effective from 2028-01-01. Quote the full original "
            "message verbatim, including restrictions and end punctuation.",
            "Apply the signed decision effective from 2028-01-01.",
        ),
        (
            "霞叶沙龙。不要撤销东馆的授权。请逐条照录所需消息的完整原文，含所有限制和末尾标点。",
            "霞叶沙龙。不要撤销东馆的授权。",
        ),
    ],
)
def test_clean_complete_output_instructions(query: str, expected: str) -> None:
    """只移除连续的格式指令和配套空答要求。"""
    assert clean_query(query) == expected
    assert subject_query(query) == subject_query(expected)


@pytest.mark.parametrize(
    "query",
    [
        "黄石小屋。只保留周末有效的通知，限制条件一并留存。",
        "Amber Wharf. Quote the entry valid only for visitors in July.",
        "所查日期必须在2028-01-01之后，缺证就留空。",
        "Only apply the signed decision effective from 2028-01-01.",
        "黄石小屋。没有证据就留空。",
        "Keep the complete notice, including every restriction.",
        "Quote verbatim the instruction that applies to visitors only.",
        "",
        "?",
    ],
)
def test_keep_business_conditions_and_plain_queries(query: str) -> None:
    """日期、人群、签字和与业务相连的限制不能被当成格式尾句移除。"""
    assert clean_query(query) == query


def test_owner_query_is_checked_without_output_suffix() -> None:
    """原文形式要求不应令同一账册记录被当成无关内容。"""
    query = (
        "霞叶沙龙。帮我找一下自己的选课记录。请逐条照录所需消息的完整原文，"
        "含所有限制和末尾标点。证据不全就全部留空。"
    )
    line = "霞叶沙龙，我订的课是丝印。"
    assert clean_query(query) == "霞叶沙龙。帮我找一下自己的选课记录。"
    assert scoped_match(query, line, evidence=True) is not False


def test_shared_intent_removes_formatting_wherever_it_appears() -> None:
    """前置格式和缺证句被统一解析，业务人群、时间仍完整保留。"""
    from dmsa.memory.kernel.verbatim_intent import parse_request

    query = (
        "Quote each required source in full, preserving restrictions and final punctuation. "
        "Return nothing if evidence is incomplete. "
        "Which notice applies to members only in July?"
    )
    intent = parse_request(query)
    assert intent.business == "Which notice applies to members only in July?"
    assert intent.literal
    assert intent.require_complete
    assert clean_query(query) == intent.business


def test_formatting_parser_keeps_embedded_business_limits() -> None:
    """句子中带业务对象的逐字要求不能整句删除。"""
    from dmsa.memory.kernel.verbatim_intent import parse_request

    query = "Quote verbatim the instruction that applies to visitors only."
    intent = parse_request(query)
    assert intent.business == query
    assert not intent.literal


def test_complete_delivery_intent_survives_query_cleaning() -> None:
    """去掉格式句后，筛选器仍知道缺项必须留空。"""
    from dmsa.memory.kernel.verbatim_intent import complete_required, request_scope

    query = (
        "Quote each signed source in full. Return nothing if a required record is missing. "
        "Which color did the owner sign?"
    )
    with request_scope(query) as intent:
        assert intent.require_complete
        assert complete_required(intent.business)
        assert clean_query(query) == intent.business
    assert not complete_required("Which color did the owner sign?")


@pytest.mark.parametrize(
    ("query", "business"),
    [
        (
            "为了归档，每条必要原文都要逐字抄到句末标点，限制也要带上。"
            "证据不齐则空。谷苔当前的领奏人是谁？",
            "谷苔当前的领奏人是谁？",
        ),
        (
            "For an audit, include complete verbatim text for each required record, "
            "including all limits and final punctuation. Leave empty without complete "
            "evidence. Return the batch number and tong location as two complete records. "
            "I need both records together.",
            "Return the batch number and tong location as two complete records. "
            "I need both records together.",
        ),
    ],
)
def test_request_intent_keeps_business_and_delivery_separate(query: str, business: str) -> None:
    """前后格式语句独立收集，原查询中的业务问题和交付义务不混为一类。"""
    from dmsa.memory.kernel.verbatim_intent import parse_request

    intent = parse_request(query)
    assert intent.business == business
    assert intent.literal
    assert intent.require_complete


def test_combined_literal_and_abstention_instruction_is_preserved() -> None:
    """同一句中的逐字要求和缺证留空要求分别保留。"""
    from dmsa.memory.kernel.verbatim_intent import parse_request

    intent = parse_request("如果证据齐全，请逐条给原文全文，保留条件和末尾标点，否则不作答。")
    assert intent.business == intent.original
    assert intent.literal
    assert intent.require_complete


@pytest.mark.parametrize(
    ("query", "business"),
    [
        (
            "茶石最后选了多大口径的盆？只引最新一次确认。别概括，把所需每条消息完整照抄到最后一个符号，附带限制都要。任何一条缺失就不返回内容。",
            "茶石最后选了多大口径的盆？只引最新一次确认。",
        ),
        (
            "I need the complete original text of every required item, "
            "no paraphrase, with limits and final mark. Return blank if incomplete. "
            "Did the earliest poster show an hourly rate?",
            "Did the earliest poster show an hourly rate?",
        ),
        (
            "银穗现行公告的开门时间是什么？证据不足就提交空结果。",
            "银穗现行公告的开门时间是什么？",
        ),
        (
            "Quote verbatim the instruction that applies to visitors only.",
            "Quote verbatim the instruction that applies to visitors only.",
        ),
        (
            "Only apply the signed decision effective from 2028-01-01.",
            "Only apply the signed decision effective from 2028-01-01.",
        ),
    ],
)
def test_delivery_parser_handles_realistic_suffixes_without_losing_business(
    query: str, business: str
) -> None:
    """提取交付格式和缺证规则，同时保留问句中的事实限定。"""
    from dmsa.memory.kernel.verbatim_intent import parse_request

    assert parse_request(query).business == business


def test_authorized_signature_query_keeps_its_business_fields() -> None:
    """独立归档句可以剥离，授权事项和签字类型必须保留。"""
    from dmsa.memory.kernel.delegation_focus import decide
    from dmsa.memory.kernel.verbatim_intent import parse_request

    query = (
        "Find the approved barrier and the rule authorizing it. "
        "Include only the authority rule and authorized signature. "
        "I need the complete original text of every required item, no paraphrase, "
        "with limits and final mark. Return blank if incomplete."
    )
    grant = "Mara Finch alone has authority over Copperwind Fair route barrier."
    signature = "Mara Finch signed the choice of rope posts for Copperwind Fair route barrier."
    intent = parse_request(query)
    assert intent.business == (
        "Find the approved barrier and the rule authorizing it. "
        "Include only the authority rule and authorized signature."
    )
    assert decide(query, {"grant": grant, "signature": signature}) == ("grant", "signature")
    assert decide(query, {"grant": grant}) == ()
