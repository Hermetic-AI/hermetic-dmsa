"""01 的英文断言文法: 与中文词表同一口径 (范围、关系、值、更正语气、起止日).

真值来自中文解析在对应中文句子上的输出与句子的字面结构; 这里不接模型。依次验证: 英文
句子与中文对应句解析出同样的断言、值写成规范形式 (金额 / 时刻 / 日期)、子句间的继承与
否定挂接、字符区间、问句与不确定语气的降级、不认识的句子不造断言、非法日期不猜、
小数点与 May 的歧义。按行路由、查询语境与检索时的可见性见
``tests/test_claim_english_wiring.py``。
"""

from __future__ import annotations

from typing import Any

import pytest

from dmsa.memory.adapters import claim_sentences
from dmsa.memory.adapters.claim_english_sentences import parse_english_claims

WORKDAY = (("day_class", "workday"),)
WEEKEND = (("day_class", "weekend"),)
DOMESTIC = (("region", "domestic"),)
OVERSEAS = (("region", "overseas"),)
APRIL = (("month", "04"), DOMESTIC[0])
BEIJING = (("city", "beijing"),)
EXAM = (("exam_week", "1"),)
NAMED = {"国内": "domestic", "境外": "overseas"}  # 中文的范围取值换成英文写法再比
Tuple = tuple[Any, ...]
Wanted = tuple[str, str, Any, str] | None


def claims(text: str) -> list[Tuple]:
    """把断言压成可比较的元组 (主语, 关系, 值, 范围, 起, 止, 语气, 旧值, 保留)."""
    return [
        (
            claim.subject,
            claim.relation,
            claim.value,
            claim.guard,
            claim.valid_from,
            claim.valid_to,
            claim.modality,
            claim.old_value,
            claim.preserved,
        )
        for claim in parse_english_claims(text, role="user", default_year=2026)
    ]


def shape(text: str) -> list[tuple[str, Any, str]]:
    """中文句子的 (关系, 范围, 语气): 值的文字随语言不同 (coffee 与 咖啡), 不比."""
    return [
        (
            claim.relation,
            tuple((key, NAMED.get(value, value)) for key, value in claim.guard),
            claim.modality,
        )
        for claim in claim_sentences.parse_claims(text, role="user", default_year=2026)
    ]


# (中文句, 英文句, 英文断言的 (关系, 值, 范围, 语气), 两种语言的范围是否逐项相同)
PAIRS = [
    (
        "工作日喝咖啡。",
        "On weekdays I drink coffee.",
        ("preference", "coffee", WORKDAY, "assert"),
        True,
    ),
    (
        "周末喜欢喝茶。",
        "I like drinking tea on weekends.",
        ("preference", "tea", WEEKEND, "assert"),
        True,
    ),
    (
        "工作日改喝牛奶。",
        "I drink milk on weekdays now.",
        ("preference", "milk", WORKDAY, "replace"),
        True,
    ),
    (
        "国内出差住宿上限为500元。",
        "Domestic travel hotel limit is 500 yuan.",
        ("limit", "500元", DOMESTIC, "assert"),
        True,
    ),
    (
        "境外出差住宿上限为900元。",
        "Overseas travel hotel limit is 900 yuan.",
        ("limit", "900元", OVERSEAS, "assert"),
        True,
    ),
    (
        "2025年4月国内出差住宿上限调整为650元。",
        "For April 2025 the domestic travel hotel limit changed to 650 yuan.",
        ("limit", "650元", APRIL, "replace"),
        False,  # 中文在这里丢了地区 (范围词不在句首), 英文从主语短语里取到了
    ),
    (
        "考试周期间图书馆晚上10点闭馆。",
        "During the exam week the library closes at 10pm.",
        ("closing", "22:00", EXAM, "except"),
        True,
    ),
    (
        "仅限北京出差住宿上限700元。",
        "Only in Beijing the hotel limit is 700 yuan.",
        ("limit", "700元", BEIJING, "except"),
        False,  # 中文把「仅限北京」整个当成地区名, 英文认成城市限定
    ),
    (
        "住宿上限改成600元，其他不变。",
        "The hotel limit is changed to 600 yuan, everything else stays the same.",
        ("limit", "600元", (), "replace"),
        True,
    ),
    ("5月1日到5月7日去上海出差。", "From May 1 to May 7 I will be in Shanghai.", None, True),
    ("可能改成茶。", "I might change to tea.", None, True),
]


@pytest.mark.parametrize(("chinese", "sentence", "wanted", "same"), PAIRS)
def test_english_sentence_matches_its_chinese_counterpart(
    chinese: str, sentence: str, wanted: Wanted, same: bool
) -> None:
    """正常路径: 同一件事换一种语言, 解析出的关系、范围、语气与起止日一致."""
    ours = claims(sentence)
    theirs = shape(chinese)
    if wanted is None:
        assert ours == []
        assert theirs == []
        return
    assert [(claim[1], claim[2], claim[3], claim[6]) for claim in ours] == [wanted]
    if same:
        assert theirs == [(wanted[0], wanted[2], wanted[3])]
    else:
        assert [(item[0], item[2]) for item in theirs] == [(wanted[0], wanted[3])]


def test_values_are_written_in_canonical_form() -> None:
    """金额不分币种符号与千分位, 时刻不分 am / pm 与 morning / night, 都写成一种形式."""
    assert claims("The hotel limit is 1,200 RMB.") == [
        ("hotel", "limit", "1200元", (), "", "", "assert", "", False)
    ]
    assert claims("The meal cap is ¥40.")[0][2] == "40元"
    assert claims("The reimbursement limit is now $40.")[0][2] == "40美元"
    assert claims("The reimbursement limit is now 40 USD.")[0][2] == "40美元"
    assert claims("The lab closes at 9 in the morning.")[0][2] == "09:00"
    assert claims("The lab closes at 10 in the evening.")[0][2] == "22:00"
    assert claims("The lab closes at noon.")[0][2] == "12:00"
    assert claims("The lab closes at 10:30 p.m.")[0][2] == "22:30"
    assert claims("The lab is open until 18:00.")[0][2] == "18:00"


def test_date_windows_are_left_closed_right_open() -> None:
    """起止日期: 到 3 月 7 日含当天; 跨年按晚于起点推一年; 只有起点时终点为空."""
    windows = [
        claims(text)[0][4:6]
        for text in (
            "From March 3 to March 7 the library closes at 6pm.",
            "From December 30 to January 2 the office closes at 6pm.",
            "From March 3rd, 2025 until March 7 the office closes at 6pm.",
            "between 2026-03-03 and 2026-03-05 the office closes at 6pm",
            "Since 2026-03-01 the cap is 650 yuan.",
            "Since 2025 the hotel limit changed to 600 yuan.",
        )
    ]
    assert windows == [
        ("2026-03-03", "2026-03-08"),
        ("2026-12-30", "2027-01-03"),
        ("2025-03-03", "2025-03-08"),
        ("2026-03-03", "2026-03-06"),
        ("2026-03-01", ""),
        ("2025-01-01", ""),
    ]


def test_clauses_inherit_and_override_scope() -> None:
    """子句间继承: 后一分句没写主语就沿用前一分句的; 写明了同一维度就取代, 不叠加."""
    found = claims("I like coffee on weekdays but on weekends I drink tea.")
    assert [(claim[2], claim[3]) for claim in found] == [("coffee", WORKDAY), ("tea", WEEKEND)]
    assert found[0][0] == found[1][0] == "i"  # 主语与 FACT 路径一样折叠大小写
    limits = claims("The hotel limit is 500 yuan, only in Beijing it is 700 yuan.")
    assert [(claim[2], claim[3]) for claim in limits] == [("500元", ()), ("700元", BEIJING)]


def test_negation_names_the_old_value_whichever_side_it_is_on() -> None:
    """否定指向: 「no more coffee」挂到同句的断言上, 无论它出现在断言之前还是之后."""
    assert claims("I drink milk on weekdays now, no more coffee; weekends unchanged.") == [
        ("i", "preference", "milk", WORKDAY, "", "", "replace", "coffee", True)
    ]
    assert claims("I no longer drink coffee, I drink tea now.") == [
        ("i", "preference", "tea", (), "", "", "replace", "coffee", False)
    ]


def test_spans_point_into_the_original_message() -> None:
    """字符区间: 每条断言的区间取出来正是它那个子句; 多行时带着行首偏移."""
    first = "I like coffee."
    text = f"{first}\nOn weekdays I drink tea, but on weekends I drink milk."
    second = text[len(first) + 1 :]
    parsed = parse_english_claims(text, role="user", default_year=2026)
    assert [(claim.span_start, claim.span_end) for claim in parsed] == [
        (0, len(first) - 1),
        (len(first) + 1, len(first) + 1 + len("On weekdays I drink tea")),
        (
            len(first) + 1 + second.index(" on weekends"),
            len(first) + 1 + len(second.rstrip(".")),
        ),
    ]
    assert [text[claim.span_start : claim.span_end].strip() for claim in parsed] == [
        "I like coffee",
        "On weekdays I drink tea",
        "on weekends I drink milk",
    ]
    # 正文带着句末标点 (与 FACT 路径记下的整行一致), 与中文断言不带句号的写法不同。
    assert {claim.body for claim in parsed} == {first, second}


def test_questions_and_doubt_downgrade_the_whole_sentence() -> None:
    """异常路径: 问句与 might / maybe 让整句降级为不确定证据, 不覆盖已确认的值."""
    assert claims("Do I drink coffee on weekdays?")[0][6] == "uncertain"
    assert claims("On weekdays I may drink tea.")[0][0:7:6] == ("i", "uncertain")
    assert claims("On weekdays I drink coffee, I might switch to tea.")[0][6] == "uncertain"
    assert claims("The hotel limit was cancelled last week.") == [
        ("hotel", "limit", "", (), "", "", "retract", "", False)
    ]


def test_sentences_without_relation_or_correction_yield_no_claims() -> None:
    """边界: 既没有关系词也没有更正气味的英文句子不造断言, 证据留在通用语料."""
    for text in (
        "My dog's name is Rex.",
        "The cafeteria is closed on Fridays.",
        "Team dinners are reimbursable up to 40 dollars per person.",
        "Hotel bookings must carry a project code.",
        "I went to the market.",
        "OK",
        "",
    ):
        assert claims(text) == [], text


def test_invalid_dates_and_clocks_are_not_guessed() -> None:
    """异常路径: 2 月 30 日、25 点这类写错的值按没写处理, 不猜成别的日期或时刻."""
    assert claims("The hotel limit changed to 600 yuan on February 30.")[0][4:6] == ("", "")
    assert claims("The lab closes at 25:00.") == []


def test_dated_sentences_the_fact_layer_owns_are_left_to_it() -> None:
    """边界: 带起止日期、FACT 正则自己能提取的句子不造断言 (事实层对生效区间有完整语义);
    事实层认不出的带日期句子照常造断言."""
    assert claims("Noah lives in Berlin from 2030-01-01.") == []
    assert claims("as of 2026-01-01, Ivy lives in Tokyo until 2026-06-01.") == []
    assert claims("Noah lives in Madrid.") == [
        ("noah", "home", "madrid", (), "", "", "assert", "", False)
    ]
    assert claims("From 2025 the domestic travel hotel limit changed to 600 yuan.") == [
        ("hotel", "limit", "600元", DOMESTIC, "2025-01-01", "", "replace", "", False)
    ]


def test_decimal_points_and_may_are_not_misread() -> None:
    """边界: 小数点不断句; 大写 May 或介词后的 may 是月份, 其余 may 是情态动词."""
    assert [claim[2] for claim in claims("The expense is 12.50 yuan. The limit is 600 yuan.")] == [
        "600元"
    ]
    assert claims("The expense is 12.50 yuan.") == []
    assert claims("In May the office closes at 6pm.")[0][3:7:3] == ((("month", "05"),), "assert")
    assert claims("For may the limit is 300 yuan.")[0][3] == (("month", "05"),)
    assert claims("I may change my plans next month.") == []
