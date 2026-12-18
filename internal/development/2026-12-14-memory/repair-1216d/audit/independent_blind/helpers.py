"""盲核推断共用的字面解析和结构校验函数。"""

from __future__ import annotations

import re
from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.gold_models import ProbeGold
from benchmarks.memory_api.spec import SideSpec


def need(condition: bool, detail: str) -> None:
    """对题面解释不能确认时停止自动推断。"""
    if not condition:
        raise MemoryApiCaseError(detail)


def answer(
    *terms: str,
    scoped: tuple[str, ...] = (),
    stale: tuple[str, ...] = (),
    foreign: tuple[str, ...] = (),
    limits: tuple[str, ...] = (),
    historical: bool = False,
    empty: bool = False,
) -> ProbeGold:
    """以独立词项建立检索点标注。"""
    return ProbeGold(
        required=tuple((term,) for term in terms),
        limit_tokens=limits,
        forbidden_current=stale,
        forbidden_scoped=scoped,
        forbidden_foreign=foreign,
        allow_empty=empty,
        view="historical" if historical else "current",
    )


def text_of(side: SideSpec) -> list[str]:
    """按原写入顺序还原请求中的文字。"""
    return [str(message["content"]) for add in side.adds for message in add["messages"]]


def value_after(text: str, markers: tuple[str, ...]) -> str:
    """使用题面中的明确字段分隔符取值。"""
    for marker in markers:
        if marker in text:
            value = text.split(marker, 1)[1].strip()
            value = re.split(r"[，,。.!?]", value, maxsplit=1)[0].strip()
            if " as " in value:
                value = value.split(" as ", 1)[0].strip()
            need(bool(value), text)
            return value
    raise MemoryApiCaseError(f"无法从原文提取字段：{text}")


def choice_from_edit(text: str) -> str:
    """按题面中的改稿表达抽取单一候选值。"""
    patterns = (
        r"初定为(.+?)[。.]?$",
        r"最终定为(.+?)[。.]?$",
        r"改到(.+?)[。.]?$",
        r"改用(.+?)[。.]?$",
        r"改找(.+?)[。.]?$",
        r"改为(.+?)[。.]?$",
        r"换成(.+?)[。.]?$",
        r"定为(.+?)[。.]?$",
        r"first chose (.+?) for ",
        r"switched to (.+?) for ",
        r"final choice .*? is (.+?)[.]?$",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match[1].strip()
    raise MemoryApiCaseError(text)


def quote(text: str) -> str:
    """提取一整段原文引号内容。"""
    match = re.search(r'[“"](.+?)[”"]', text)
    if match is None:
        raise MemoryApiCaseError(text)
    return match[1]


def changed_paths(left: Any, right: Any, path: str = "") -> list[str]:
    """逐叶比较左右题面，核验唯一受控变量。"""
    if type(left) is not type(right):
        return [path]
    if isinstance(left, dict):
        return [
            changed
            for key in left.keys() | right.keys()
            for changed in changed_paths(left.get(key), right.get(key), f"{path}.{key}")
        ]
    if isinstance(left, (list, tuple)):
        out = [
            changed
            for index, (a, b) in enumerate(zip(left, right, strict=False))
            for changed in changed_paths(a, b, f"{path}[{index}]")
        ]
        start = min(len(left), len(right))
        end = max(len(left), len(right))
        out.extend(f"{path}[{i}]" for i in range(start, end))
        return out
    return [] if left == right else [path]


def signer_and_rule(rule: str, form: str) -> tuple[str, str, str]:
    """读取授权人、表单填写人及其提案。"""
    names = (
        "翟书",
        "孟虹",
        "周训",
        "井澜",
        "傅莺",
        "Jean Duke",
        "Safia Lowe",
        "Will Hunt",
        "Elin Yates",
        "Bina Roy",
    )
    authorized = next((name for name in names if name in rule), None)
    if authorized is None:
        raise MemoryApiCaseError(rule)
    signer = re.search(
        r"(?:盖章人是|签核人是|签章人是|落款人是|签字人是|"
        r"signature belongs to |seal belongs to |stamp belongs to )(.+)$",
        form,
    )
    proposed = re.search(r"(?:为|lists )(.+?)(?:，|,|\.|$)", form)
    if signer is None or proposed is None:
        raise MemoryApiCaseError(form)
    return authorized, proposed[1], signer[1].rstrip("。. ")


def handover_authority(text: str) -> str:
    """按交接原句识别唯一审批人。"""
    patterns = (
        r"改由(.+?)独批",
        r"签批权交给(.+?)，",
        r"交给(.+?)全权决定",
        r"早餐(.+?)接任审批人",
        r"由(.+?)接手定夺",
        r"approval passes to ([A-Z][A-Za-z]+)",
        r"([A-Z][A-Za-z]+) takes over as approver",
        r"final say goes to ([A-Z][A-Za-z]+)",
        r"decision rights move to ([A-Z][A-Za-z]+)",
        r"rights passes to ([A-Z][A-Za-z]+)",
        r"rights move to ([A-Z][A-Za-z]+)",
        r"([A-Z][A-Za-z]+) alone takes the chair",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match[1]
    raise MemoryApiCaseError(text)


def value_for_entity(text: str) -> str:
    """提取短句中实体后面的答案值。"""
    match = re.search(r"(?:I chose |I ride with )(.+?)(?: for my| according to)", text)
    if match:
        return match[1]
    value = value_after(
        text,
        (
            " lists ",
            " gives ",
            " is ",
            "是",
            "安排为",
            "登记为",
            "改为",
            "改到",
            "改用",
            "为",
            "选了",
            "排在",
            "提货点在",
            "在",
        ),
    )
    return value.removeprefix("for ").removeprefix("listed as ")
