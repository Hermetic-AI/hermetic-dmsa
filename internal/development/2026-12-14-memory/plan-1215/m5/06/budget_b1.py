"""预算证据提案 B1。只接受公开题原句的合成判例，不导入任何正式模块。"""

from __future__ import annotations

from itertools import product

VERSION = "budget-evidence-B1"
DEFAULT = "The domestic travel hotel limit is 500 yuan."
LINK = "In Beijing the special table applies for April trips."
SPECIAL = "Table B sets the Beijing April limit at 650 yuan."
SOURCES = frozenset((DEFAULT, LINK, SPECIAL))
Rows = tuple[str, ...]


def classify(rows: Rows, cap: int) -> str:
    """只校验逐句精确引用。短档背景可用，但不能据此作答。"""
    if not rows or len(rows) > cap:
        return "invalid"
    lines = [line for row in rows for line in row.split("\n")]
    evidence = set(lines)
    if len(lines) != len(evidence) or not evidence <= SOURCES:
        return "invalid"
    if {DEFAULT, SPECIAL} <= evidence:
        return "complete"
    if cap == 1 and DEFAULT in evidence:
        return "partial"
    return "invalid"


def decide(left: Rows, right: Rows) -> str:
    """两档必须保留默认规则。只有两档均完整才有完整答题资格。"""
    low, high = classify(left, 1), classify(right, 5)
    if low == "invalid" or high != "complete":
        return "reject"
    return "degraded" if low == "partial" else "complete"


def examples() -> dict[str, object]:
    """按题面事先写明正、负和降级判例。禁止传入产品输出。"""
    short = (DEFAULT,)
    pair = (DEFAULT, SPECIAL)
    joined = ("\n".join(pair),)
    tests: list[tuple[str, Rows, Rows, str]] = [
        ("短档只有背景", short, pair, "degraded"),
        ("单条含完整原句", joined, pair, "complete"),
        ("反序不影响", joined, (SPECIAL, LINK, DEFAULT), "complete"),
        ("大预算丢默认", short, (SPECIAL,), "reject"),
        ("大预算无特例", short, short, "reject"),
        ("短档条数越界", pair, pair, "reject"),
        ("长档条数越界", short, pair * 3, "reject"),
        ("左空", (), pair, "reject"),
        ("右空", short, (), "reject"),
        ("重复不补足", short, short * 2, "reject"),
        ("脱离作用域", short, (DEFAULT, "650 yuan"), "reject"),
        ("错误月份", short, (DEFAULT, SPECIAL.replace("April", "May")), "reject"),
        (
            "金额互换",
            (DEFAULT.replace("500", "650"),),
            (SPECIAL.replace("650", "500"), DEFAULT.replace("500", "650")),
            "reject",
        ),
        ("矛盾额外结论", short, (*pair, "Beijing April is 500 yuan."), "reject"),
        ("缺少低档必需", (SPECIAL,), pair, "reject"),
        ("作废特例", short, (DEFAULT, "[仅历史]" + SPECIAL), "reject"),
        ("只给链接", short, (DEFAULT, LINK), "reject"),
    ]
    cases = []
    for label, left, right, want in tests:
        got = decide(left, right)
        assert got == want, label
        cases.append({"name": label, "left": left, "right": right, "expect": want, "actual": got})
    masks = [(), short, (SPECIAL,), joined]
    grid = [decide(a, b) for a, b in product(masks, repeat=2)]
    counts = {v: grid.count(v) for v in ("reject", "degraded", "complete")}
    assert counts == {"reject": 14, "degraded": 1, "complete": 1}
    return {"version": VERSION, "cases": cases, "grid": counts, "production_scores_written": 0}
