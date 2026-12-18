"""生效日纯函数回归，仅使用自造的业务条款和行标识。"""

import pytest

from dmsa.memory.kernel.effective_focus import decide, wants


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("when", "expected"),
    [
        ("二〇二四年二月二十八日", "old"),
        ("2024年2月29日", "current"),
        ("２０２４－０３－０１", "current"),
        ("2025/02/28", "next"),
    ],
)
def test_year_and_order(when: str, expected: str, reverse: bool) -> None:
    """跨闰日的连续调价按生效日选择，写入顺序不影响结果。"""
    rows = {
        "old": "二〇二四年二月二十九日前托运器材仅限十件。",
        "current": "自2024年2月29日起托运器材仅限八件，易碎品除外。",
        "next": "2025年2月28日起托运器材改为五件。",
        "other": "2024年2月29日起存放器材免费。",
    }
    if reverse:
        rows = dict(reversed(rows.items()))
    query = f"{when}托运器材有何限制？"
    assert wants(query)
    assert decide(query, rows) == (expected,)


@pytest.mark.parametrize("word", ["May 2nd, 2028", "2 May 2028", "2nd of May 2028", "2028-05-02"])
def test_boundaries(word: str) -> None:
    """同一天严格晚于不适用，含当日的截止条款仍适用。"""
    rows = {
        "early": "Racks installed on or before May 2, 2028 require a seal.",
        "late": "Racks installed after 2 May 2028 use a QR code.",
    }
    assert decide(f"Seal for racks installed on {word}?", rows) == ("early",)
    assert decide("Racks installed on 3 May 2028", rows) == ("late",)
    assert decide("Racks installed", rows, day="2028-05-03") == ("late",)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("before Oct. 9", "from October 9 onward"),
        ("prior to 9 October", "starting on Oct 9th"),
        ("before October 9", "on or after October 9"),
    ],
)
def test_result_word_does_not_outvote_date(before: str, after: str) -> None:
    """分界点两侧的结果词不对称，不能优先挑重复查询词的旧条款。"""
    rows = {
        "a": f"Parcels accepted {before} require a paper label.",
        "b": f"Parcels accepted {after} require a barcode.",
    }
    assert decide("Label for parcels accepted on October 9?", rows) == ("b",)
    assert decide("Parcels accepted on October 8", rows) == ("a",)


@pytest.mark.parametrize("end", ["以前（含）", "及以前", "（含当日）前"])
def test_inclusive_end(end: str) -> None:
    """中文含当日和严格晚于配对。"""
    rows = {"prior": f"八月十日{end}验收设备凭签字。", "later": "8月10日之后验收设备凭印章。"}
    assert decide("八月十日验收设备需要什么？", rows) == ("prior",)
    assert decide("八月十一号验收设备需要什么？", rows) == ("later",)


def test_day_and_business_date() -> None:
    """参数可补全年份。两个日期相冲突时不得推断另一年。"""
    rows = {"a": "自2028-07-02起安装门禁需复核。", "b": "2028-07-02前安装门禁无需复核。"}
    assert decide("安装门禁", rows, day="2028-07-02") == ("a",)
    assert decide("七月一日安装门禁", rows, day="2028-07-01") == ("b",)
    assert decide("七月一日安装门禁", rows) is None
    assert decide("2027年7月2日安装门禁", rows, day="2028-07-02") == ()
    assert decide("安装门禁", rows, day="2028-02-30") == ()


def test_related_rules_only() -> None:
    """同主题空档不能借其他业务填补，未发现业务关联则不介入。"""
    rows = {"x": "8月9日前图纸存档需双签。", "y": "8月9日起样品存档需密封。"}
    assert decide("8月9日图纸存档", rows) == ()
    assert decide("8月9日回收废料", rows) is None
    assert decide("8月9日", rows) is None
    assert decide("8月9日图纸存档", {}) is None


def test_intact_row() -> None:
    """分条输入只保留适用的整条，不拼接相邻条款或删去例外。"""
    rows = {
        "a": "第一条：三月三日前办理销户使用纸质证明。",
        "b": "第二条：三月三日起办理销户使用电子证明，仅限本人，代办除外。",
        "c": "第三条：三月三日起申请开户携带证件。",
        "d": "草案：三月三日起办理销户无需证明。",
    }
    assert decide("三月三日办理销户", rows) == ("b",)
    assert "代办除外" in rows["b"]
    assert decide("三月三日办理销户", {"mixed": rows["a"] + rows["b"]}) is None


def test_interval_and_gap() -> None:
    """区间需要同时满足起点和终点。"""
    rows = {"a": "2026-04-01至2026-04-30仓库盘点须双人登记。"}
    assert decide("仓库盘点", rows, day="2026-04-30") == ("a",)
    assert decide("仓库盘点", rows, day="2026-05-01") == ()
    assert decide("仓库盘点", rows, day="2025-04-10") == ()


@pytest.mark.parametrize("text", ["2025 EUR 85", "EUR 2024", "May 2025", "3.14 元", "四月采购", ""])
def test_no_bare_sum_or_month(text: str) -> None:
    """金额、月份和空查询不是完整日期。"""
    assert not wants(text)
    assert decide(text, {"a": "采购费六月一日起调整。"}) is None


def test_ambiguous() -> None:
    """只支持单日业务选择，不为缺上下文的多日期、无方向和并列矛盾猜答案。"""
    rows = {"a": "三月一日起场地收费100元。", "b": "三月一日起场地收费200元。"}
    assert decide("三月二日场地收费", rows) is None
    assert decide("对比三月一日和三月二日场地收费", rows) is None
    assert decide("二月三十日场地收费", rows) is None
    assert decide("三月二日场地收费", {"x": "三月一日场地收费100元。"}) is None


@pytest.mark.parametrize(
    ("query", "row"),
    [
        ("七月二日行李寄存", "七月一日起车辆寄存免费。"),
        ("七月二日图纸存档", "七月一日起样品存档需密封。"),
        ("七月一日滞纳金", "自七月一日起调整咨询费。滞纳金另计。"),
        ("July 2 orders placed in Berlin", "Orders placed in Oslo from July 1 use paper slips."),
        ("Badge fee on May 3", "Permit fee before May 9 is 20."),
        ("七月一日咨询费", "七月一日前后咨询费另计。"),
    ],
)
def test_wrong_topic(query: str, row: str) -> None:
    """不能把业务、地点或分句各异的条款用作依据。"""
    assert decide(query, {"x": row}) is None


def test_month_and_money() -> None:
    """月名与货币数量并列时不能凭金额构造业务日。"""
    assert not wants("May 25 EUR")
    assert not wants("May 5.5 EUR")
    assert wants("May 25 EUR 85")
    assert decide("May 25 EUR 85 parking", {"a": "Parking from May 25 costs EUR 85."}) == ("a",)


def test_interval_exclusive() -> None:
    """含起点但不含终点，并排的日期无法确定时回常规检索。"""
    rows = {"m": "Lab visits from July 1 and before July 5 require approval."}
    assert decide("Lab visits on July 1", rows) == ("m",)
    assert decide("Lab visits on July 5", rows) == ()
    rows["a"] = "Lab visits from 2025-07-05 require clearance."
    assert decide("Lab visits on July 5, 2025", rows) is None


def test_calendar_and_direction() -> None:
    """日历及方向不明时不靠行序选，含当日的开始条款可精确定位。"""
    assert decide("零零零零年五月一日兑换", {"a": "五月一日起兑换用新卡。"}) is None
    assert decide("五月一日兑换", {"a": "五月一日（含）之后兑换用新卡。"}) == ("a",)
    assert decide("五月一日兑换", {"a": "自五月一日兑换用新卡。"}) == ("a",)
    assert (
        decide("五月一日兑换", {"a": "五月一日起兑换用新卡。", "b": "截至五月三日兑换用旧卡。"})
        is None
    )
    assert (
        decide("五月一日兑换或激活", {"a": "五月一日起兑换用新卡。", "b": "五月一日起激活用旧卡。"})
        is None
    )
