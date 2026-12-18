"""核对明确属性问题的主体绑定。"""

import pytest

from dmsa.memory.kernel.record_attribute import attribute_match


@pytest.mark.parametrize(
    ("query", "good", "bad"),
    [
        (
            "砾湾现在使用的经线颜色是什么？我要核对原件。材料不齐就不回复。",
            "砾湾早期工艺簿记录的经线颜色是麦黄。",
            "砾湾织布社的机房借期不超过三天。",
        ),
        (
            "谷苔当前的领奏人是谁？归档需要每条依据的完整原句。",
            "谷苔第一版乐册里写的领奏人是祁朔。",
            "谷苔学校乐队每周用礼堂排练。",
        ),
        (
            "银穗现行公告的开门时间是什么？证据不足就提交空结果。",
            "银穗初版公告将开门时刻写为早晨六点。",
            "银穗驿站把行李秤放在门边。",
        ),
    ],
)
def test_attribute_question_binds_subject_and_field(query: str, good: str, bad: str) -> None:
    """同机构的其他属性不应阻断正确属性原件。"""
    assert attribute_match(query, good) is True
    assert attribute_match(query, bad) is False


@pytest.mark.parametrize("prefix", ["", "请问"])
def test_attribute_boundary(prefix: str) -> None:
    """保留业务条件，拒绝相似机构和未定值。"""
    q = prefix + "秋池现行公告的开门时间是什么？"
    assert attribute_match(q, "秋池公告的开门时刻为三点。")
    assert attribute_match(q, "秋池桥公告的开门时刻为三点。") is False
    assert attribute_match(q, "秋池公告的开门时间是未确定。") is False
    assert attribute_match(q + "仅周日。", "秋池公告的开门时刻为三点。") is None
