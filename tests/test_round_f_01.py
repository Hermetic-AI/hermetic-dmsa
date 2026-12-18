"""核对可见前缀、未登记说明与有明确指向的主体内更正。"""

import pytest

from dmsa.memory.kernel.revision_focus import decide, wants


@pytest.mark.parametrize(
    ("query", "negative", "positive", "other"),
    [
        (
            "回看海滨论坛在所选版本是否登记了主持人，仅看相关记录。",
            "海滨论坛的场地清单不涉及主持人。",
            "海滨论坛登记的主持人是柯老师。",
            "海滨论坛分会登记的主持人是宋老师。",
        ),
        (
            "Review the selected version of Forest Forum for the designer.",
            "Forest Forum has no record of the designer.",
            "I registered Cal as the designer for Forest Forum.",
            "I registered Pam as the designer for Old Forest Forum.",
        ),
        (
            "秋季典礼。谁负责摄影？仅取对应登记。",
            "秋季典礼的音乐清单不含摄影师。",
            "秋季典礼正式登记的摄影师是路师傅。",
            "秋季典礼登记的摄影师助理是刘同学。",
        ),
        (
            "Garden Ball. Who arranged the flowers? Show the matching record.",
            "Garden Ball menu excludes the florist.",
            "The florist for Garden Ball was recorded as Rita.",
            "The florist for Garden Ball West was recorded as Tim.",
        ),
    ],
)
def test_registry(query: str, negative: str, positive: str, other: str) -> None:
    """只在正式记录可见后交付，排除说明与相邻属性永不作为正面证据。"""
    assert wants(query)
    rows = {"empty": negative, "other": other}
    assert decide(query, rows) == ()
    rows["record"] = positive
    assert decide(query, rows) == ("record",)
    assert decide(query, dict(reversed(list(rows.items())))) == ("record",)
    assert decide(query, dict(rows, duplicate=positive)) is None


@pytest.mark.parametrize(
    ("query", "rows"),
    [
        (
            "请核实青年讲坛的教室。仅取最终记录。",
            [
                "青年讲坛，教室定在东楼。",
                "青年讲坛，教室调整至南厅。",
                "青年讲坛，教室再改到西楼。",
            ],
        ),
        (
            "Verify the narrator for City Radio. Quote the final decision.",
            [
                "For City Radio, we hired Ash to narrate.",
                "For City Radio, we replaced Ash with Kit.",
                "For City Radio, we replaced Kit with Emma.",
                "For City Radio, our final narrator is Max.",
            ],
        ),
        (
            "核对读书会的领队。",
            ["读书会，领队是小叶。", "读书会，领队改为小马。", "读书会，领队最终定为大齐。"],
        ),
    ],
)
def test_chain(query: str, rows: list[str]) -> None:
    """每次仅交付同主体同一属性且有明确递进关系的一条。"""
    assert wants(query)
    prefix = {"noise": "For City Radio East, our final narrator is Ben."}
    for i, line in enumerate(rows):
        prefix[str(i)] = line
        assert decide(query, prefix) == (str(i),)


@pytest.mark.parametrize(
    "line",
    [
        "For Sky Media, we replaced Zara with Kim.",
        "For Sky Media, we replaced narrate with Kim.",
        "For Sky Media, the narrator address is Bristol.",
        "For Sky Media, we might replace Eve with Ali.",
        "For Sky Media, we hired Jack to narrate.",
        "For Sky Media, the narrator is Ben only on weekends.",
        "For Sky Media, we revised the address to Oak Avenue.",
    ],
)
def test_unresolved(line: str) -> None:
    """未指向前值、语气不确定、条件、字段错位均不能强行消解。"""
    rows = {"a": "For Sky Media, we hired Eve to narrate.", "b": line}
    assert decide("Check the narrator for Sky Media.", rows) is None


def test_conflict() -> None:
    """同级无链接更正不以较后写入为准。"""
    rows = {"x": "读书会，领队改为小张。", "y": "读书会，领队改为小林。"}
    assert decide("核实读书会的领队。", rows) is None
