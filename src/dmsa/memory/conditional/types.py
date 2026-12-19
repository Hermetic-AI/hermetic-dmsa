"""领域字段、候选事实、独立授权与回放检查。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.coding.models import require_identifier


@dataclass(frozen=True)
class DomainField:
    """含义和角色用于阻止同类型不同用途的字段被合并。"""

    name: str
    kind: Literal["enum", "number", "date", "version"]
    meaning: str
    role: str = "applies"
    unit: str = ""

    def __post_init__(self) -> None:
        """注册之前核对身份与类型。"""
        for item in (self.name, self.meaning, self.role):
            require_identifier(item, "field")
        if self.kind not in ("enum", "number", "date", "version"):
            raise Invalid("unsupported field type")
        if self.unit != "":
            require_identifier(self.unit, "unit")


@dataclass(frozen=True)
class Interval:
    """含下界、不含上界的有界区间。"""

    start: str
    stop: str


Where = dict[str, str | tuple[str, ...] | Interval | None]


@dataclass(frozen=True)
class Change:
    """来自原文的提案。空字典显式声明该事实不限，缺失条件用 None。"""

    subject: str
    attribute: str
    value: str
    source: str
    where: Where
    intent: Literal["add", "replace", "retract", "delete"] = "add"
    target: str = ""
    unit: str = ""
    multiple: bool = False
    schema_version: int | None = None


@dataclass(frozen=True)
class Grant:
    """可信调用方提供的独立批准记录，绑定对象、操作和范围。"""

    subject: str
    attribute: str
    intent: str
    where: Where
    approval: str
    unit: str = ""
    target: str = ""


@dataclass(frozen=True)
class Probe:
    """提交前独立断言。expected 为 None 表示结果和来源都必须保持。"""

    context: dict[str, str]
    expected: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Fact:
    """一次写入的有效范围及其依据。"""

    key: str
    value: str
    source: str
    approval: str
    where: Where
    revision: int
    action: str
    target: str


@dataclass(frozen=True)
class Answer:
    """未知时列出可能分支，不能把分支当确定值。"""

    status: str
    facts: tuple[Fact, ...]
    missing: tuple[str, ...] = ()

    @property
    def values(self) -> tuple[str, ...]:
        """返回排序去重的匹配值。"""
        return tuple(sorted({f.value for f in self.facts}))


@dataclass(frozen=True)
class Plan:
    """通过模拟的修订或实际提交回执。"""

    action: str
    target: str
    where: Where
    before: int
    revision: int
    checked: int
