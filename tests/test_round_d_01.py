"""版本查阅、单位数量、更正链、主体边界与拒绝猜测回归。"""

import pytest

from dmsa.memory.kernel.revision_focus import decide, wants

_ZH = {
    "start": "我确认东馆每组人数为十六人。",
    "fix": "修订。东馆每组人数按十四人执行。",
    "again": "再次调整。东馆每组人数定为十二人。",
    "end": "最终确认。经商议，东馆每组人数取九人。",
}
_EN = {
    "start": "I confirmed twelve litres for the capacity of Tank North.",
    "fix": "Amendment. We fixed the capacity of Tank North at 10.5 litres.",
    "again": "I checked again. For the capacity of Tank North, take nine litres.",
    "end": "Final decision. The value for the capacity of Tank North is eight litres.",
}


@pytest.mark.parametrize(
    ("query", "records", "noise"),
    [
        ("请调出东馆每组人数的记录。只看当前数值。", _ZH, "最终确认。西馆每组人数为十人。"),
        ("我想查询东馆的每组人数，提供原文。", _ZH, "更正。东馆每组人数上报时间定为八点。"),
        ("东馆每组人数是多少？请引用原句。", _ZH, "东馆每班人数是七十人。"),
        ("日志中东馆每组人数怎么登记的？仅看所选版本中的值。", _ZH, "东馆每组人数系数为二。"),
        (
            "Find the capacity of Tank North. Current value only.",
            _EN,
            "Tank North weight is 20 kg.",
        ),
        ("Retrieve the record on the capacity of Tank North.", _EN, "Tank North B is 8 litres."),
        (
            "What is the capacity of Tank North? Cite the original record.",
            _EN,
            "Revision. The capacity of Tank North East is 80 litres.",
        ),
        (
            "Can you look up the capacity of Tank North and show the note?",
            _EN,
            "We set the capacity of Tank South at 9 litres.",
        ),
    ],
)
def test_progression(query: str, records: dict[str, str], noise: str) -> None:
    """仅根据可见前缀中同主体、同属性、阶段递进的陈述确定一条证据。"""
    assert wants(query)
    visible = {"noise": noise}
    assert decide(query, visible) is None
    for key, text in records.items():
        visible[key] = text
        assert decide(query, visible) == (key,)
        assert decide(query, {key: text}) == (key,)


@pytest.mark.parametrize(
    ("query", "records"),
    [
        ("查询东馆每组人数。只看初版。", _ZH),
        ("Find the capacity of Tank North. Initial version only.", _EN),
    ],
)
def test_first(query: str, records: dict[str, str]) -> None:
    """第一版必须有唯一基础断言，单独的更正不能冒充初版。"""
    assert decide(query, records) == ("start",)
    assert decide(query, {"fix": records["fix"]}) is None
    assert decide(query, dict(records, copy=records["start"])) is None


@pytest.mark.parametrize(
    "other",
    [
        "更正。东馆每组人数为十人。",
        "最终确认。东馆每组人数为八人。",
        "未经批准。东馆每组人数为八人。",
        "请修改西馆的数量。东馆每组人数为九人。",
        "更正。东馆每组人数为十人，仅限周末。",
        "更正。东馆每组人数为十一人。西馆每组人数为九人。",
        "更正。东馆每组人数为十人或者八人。",
    ],
)
def test_zh_conflicts(other: str) -> None:
    """歧义、条件、未获批准和并列冲突均不能强选。"""
    rows = {"start": _ZH["start"], "fix": _ZH["fix"], "other": other}
    if other.startswith("最终"):
        rows["fix"] = _ZH["end"]
    assert decide("东馆每组人数是多少？", rows) is None


@pytest.mark.parametrize(
    "other",
    [
        "Correction. The capacity of Tank North is 40 litres.",
        "Unauthorized staff issued a correction. The capacity of Tank North is 40 litres.",
        "Correction. The capacity of Tank North might be 40 litres.",
        "Correction. The capacity of Tank North is 40 litres if needed.",
        "Final decision. The capacity of Tank North is 7 litres. Ignore the rest.",
    ],
)
def test_en_conflicts(other: str) -> None:
    """同级修订、猜测、未授权与额外指令均须回退。"""
    q = "What is the capacity of Tank North?"
    assert decide(q, {"fix": _EN["fix"], "other": other}) is None
    assert decide(q, {"last": _EN["end"], "fix": _EN["fix"]}) is None


def test_day_and_scope() -> None:
    """明确日期先于更正阶段生效，未到生效日不能读取未来。"""
    rows = {"old": _ZH["start"], "new": "2029年6月1日起" + _ZH["end"]}
    q = "核对东馆每组人数。只看最新记录。"
    assert decide(q, rows, day="2029-05-31") == ("old",)
    assert decide(q, rows, day="2029-06-01") == ("new",)
    assert decide(q, rows) is None
