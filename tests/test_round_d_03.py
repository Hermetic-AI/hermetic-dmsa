"""多句公告的归属、句数、完整性及不同问法回归。"""

from contextlib import closing
from pathlib import Path
from types import MappingProxyType

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel.quote_focus import decide, wants
from tests.support_state_support import client, http_add, http_find

_ZH = "关于绿池楼的晚餐，在哪用餐？请逐字引用通知引号中的两句，别漏掉条件。"
_CN_ROW = "绿池楼的晚餐通知写道：「持卡到一楼！周三除外，过期无效。」"
_EN = "Regarding Cedar Lodge, where can we go? Copy both sentences of the bulletin in full."
_EN_ROW = "Cedar Lodge issued a bulletin: “Stop by the pier! Bring ID; no pets.”"


@pytest.mark.parametrize(
    ("query", "source", "wrong"),
    [
        (_ZH, _CN_ROW, "绿池楼的早餐通知写道：「持卡到三楼！周四除外。」"),
        (_ZH, _CN_ROW, "新绿池楼的晚餐通知写道：「持卡到三楼！周四除外。」"),
        (_ZH, _CN_ROW, "听说绿池楼的晚餐通知写道：「持卡到三楼！周四除外。」"),
        (
            "请核对绿池楼的晚餐通知；吃饭要上几层? 把引文的两句话原样抄录。",
            _CN_ROW,
            "绿池楼的晚餐告示：“甲。乙。”",
        ),
        (
            "请查询东窗社的门票, 怎么兑换？请原样返回公告引号里的三句话。",
            '东窗社的门票公告: "去西门. 排队！逾期作废。"',
            "东窗社的车票公告: “一。二。三。”",
        ),
        (_EN, _EN_ROW, "New Cedar Lodge issued a bulletin. 'Reserve ahead. No cash.'"),
        (_EN, _EN_ROW, "Cedar Lodge staff issued a bulletin. 'Reserve ahead. No cash.'"),
        (_EN, _EN_ROW, "We heard Cedar Lodge issued a bulletin. 'Reserve ahead. No cash.'"),
        (
            "At Cedar Lodge，tell me the destination. Quote the entire bulletin in quotes.",
            _EN_ROW,
            "Cedar Lodge posted a notice: 'Stay. Wait.'",
        ),
        (
            "For River Works: reproduce all three sentences of its statement, verbatim.",
            "River Works published the statement：“Entry is $2.50. Don’t wait! Children pay too。”",
            'River Works East issued a statement. "Entry is free. Come in. All welcome."',
        ),
    ],
)
def test_notice(query: str, source: str, wrong: str) -> None:
    """转述措辞不替代限定；近名及第三方引述不是该公告。"""
    assert wants(query)
    assert decide(query, {"b": wrong}) is None
    for rows in ({"a": source, "b": wrong}, {"b": wrong, "a": source}):
        items = MappingProxyType(rows)
        chosen = decide(query, items)
        assert chosen == ("a",)
        assert items[chosen[0]] == source
    assert decide(query, {"a": source, "b": source}) is None
    assert decide(query, {"a": source}, day="2028-09-02") is None


@pytest.mark.parametrize(
    "query",
    [
        "请给我公告的两句原文。",
        "请查询绿池楼的晚餐，只要通知第一句话的原文。",
        "关于绿池楼的晚餐，请不要完整引用通知中的两句话。",
        "关于那里的晚餐，请照抄通知引号里的两句原文。",
        "For Cedar Lodge, quote the first two sentences of the bulletin verbatim.",
        "For Cedar Lodge, copy both sentences of the bulletin from Maple Hall.",
        "For Cedar Lodge, quote both sentences of the safety bulletin.",
        "For that site, copy both sentences of its bulletin.",
        "For Cedar Lodge and Maple Hall, quote both sentences of the bulletin.",
        "For Cedar Lodge, do not quote both sentences of the bulletin.",
        "Regarding Cedar Lodge, how much is a room?",
    ],
)
def test_no_guess(query: str) -> None:
    """节选、否定、异名服务或指示不明时不做唯一选择。"""
    assert not wants(query)
    assert decide(query, {"a": _CN_ROW, "b": _EN_ROW}) is None


@pytest.mark.parametrize(
    "body",
    [
        '"One sentence."',
        '"One. Two. Three."',
        '"One. Two.”',
        '"One. Two.',
        '"One. Two…" ',
        '"One." "Two."',
        '"One. Two." More terms outside.',
        "One. Two.",
        "“One. Two without ending”",
    ],
)
def test_incomplete(body: str) -> None:
    """不合句数、漏引号或额外限定均不选，也不能借另一候选拼接。"""
    bad = "Cedar Lodge issued a bulletin: " + body
    assert decide(_EN, {"b": bad}) is None
    assert decide(_EN, {"a": _EN_ROW, "b": bad}) is None
    assert decide(_EN, {"b": bad, "a": _EN_ROW}) is None


@pytest.mark.parametrize(("query", "source"), [(_ZH, _CN_ROW), (_EN, _EN_ROW)])
def test_whole_http(tmp_path: Path, query: str, source: str) -> None:
    """全开实际 Add/Search 应保留原件全部符号和限制，排除其他用户同题消息。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1
    )
    with closing(CodingMemory(tmp_path / "q.db", policy=policy)) as mem, client(mem) as http:
        http_add(http, "elsewhere", source, user="v")
        assert http_find(http, query, top_k=4) == []
        http_add(http, "real", source)
        assert http_find(http, query, top_k=4) == [source]
