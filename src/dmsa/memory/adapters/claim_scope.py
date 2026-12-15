"""条件化局部更新的断言类型与值精炼: 范围词从值文本中剥离.

对应开发手册 01 方向「拆出事实和限制」: 断言的主体、关系、值、适用范围、
起止日和更正语气由 :mod:`dmsa.memory.adapters.claim_sentences` 按原句位置
拆分; 本模块定义断言的数据结构与语气档位, 并把既有 FACT 正则提取的值
文本 (如「在工作日喝咖啡」) 精炼成裸值加范围, 让既有英文/中文同键路径
拿到与断言层一致的范围语义. 主语与关系省略时由写入侧
(:mod:`dmsa.memory.coding.scope_store`) 依据库内唯一候选做确定性继承.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from dmsa.memory.adapters.claim_patterns import (
    AMOUNT_RE,
    CITY_LIMIT_RE,
    DAY_CLASS_RE,
    EXAM_WEEK_RE,
    MONTH_RE,
    TIME_RE,
    WEEKEND_RE,
    cn_number,
)
from dmsa.memory.kernel.scope_guards import Guard, normalize_guard

# 断言的更正语气档位; 与提案校验的 ADD/REPLACE/EXCEPT/RETRACT/UNCERTAIN 对应.
MODALITY_ASSERT = "assert"
MODALITY_REPLACE = "replace"
MODALITY_EXCEPT = "except"
MODALITY_UNCERTAIN = "uncertain"
MODALITY_RETRACT = "retract"

__all__ = [
    "MODALITY_ASSERT",
    "MODALITY_EXCEPT",
    "MODALITY_REPLACE",
    "MODALITY_RETRACT",
    "MODALITY_UNCERTAIN",
    "ScopedClaim",
    "refine_fact_value",
    "value_shape",
]


@dataclass(frozen=True)
class ScopedClaim:
    """一条带适用范围与来源区间的断言.

    ``guard`` 是适用范围 (空元组 = 无条件); ``valid_from``/``valid_to`` 是
    有效日区间 (左闭右开, 空串 = 无界); ``span_start``/``span_end`` 是相对
    整条消息正文的字符区间 (左闭右开); ``old_value`` 是否定子句点名的旧值;
    ``preserved`` 表示句中明示「照旧/不变」保留其余范围.
    """

    subject: str
    relation: str
    value: str
    guard: Guard
    valid_from: str = ""
    valid_to: str = ""
    modality: str = MODALITY_ASSERT
    span_start: int = 0
    span_end: int = 0
    body: str = ""
    role: str = "user"
    old_value: str = ""
    preserved: bool = False

    def with_modality(self, modality: str) -> ScopedClaim:
        """返回替换语气档位后的同内容断言, 供句级降级复用."""
        return ScopedClaim(
            subject=self.subject,
            relation=self.relation,
            value=self.value,
            guard=self.guard,
            valid_from=self.valid_from,
            valid_to=self.valid_to,
            modality=modality,
            span_start=self.span_start,
            span_end=self.span_end,
            body=self.body,
            role=self.role,
            old_value=self.old_value,
            preserved=self.preserved,
        )


def value_shape(value: str) -> str:
    """把值归类成 time/amount/text 三种形态, 供省略关系时的候选形态匹配."""
    if AMOUNT_RE.search(value):
        return "amount"
    if TIME_RE.search(value):
        return "time"
    return "text"


def refine_fact_value(value_text: str) -> tuple[str, Guard]:
    """从 FACT 正则提取的值文本中剥出范围词, 返回 (裸值, guard).

    「在工作日喝咖啡」→ ("咖啡", (("day_class", "workday"),)); 无范围词时
    裸值只去掉句首介词与动词前缀, guard 为空, 行为与旧实现兼容.
    """
    pairs: list[tuple[str, str]] = []
    for pattern, key, value in (
        (DAY_CLASS_RE, "day_class", "workday"),
        (WEEKEND_RE, "day_class", "weekend"),
        (EXAM_WEEK_RE, "exam_week", "1"),
    ):
        if pattern.search(value_text):
            pairs.append((key, value))
    found = MONTH_RE.search(value_text)
    month = cn_number(found.group(1)) if found else None
    if month is not None and 1 <= month <= 12:
        pairs.append(("month", f"{month:02d}"))
    limited = CITY_LIMIT_RE.search(value_text)
    if limited and limited.group(1):
        pairs.append(("city", limited.group(1)))
    bare = value_text
    for word in ("考试周期间", "考试周", "工作日", "平时", "周末", "周六", "周日"):
        bare = bare.replace(word, "")
    bare = re.sub(r"^(?:在|把|改|到|延|为|喝|用|吃|也|喜欢|爱)+", "", bare)
    bare = re.sub(r"^[ , ，。]+|[ , ，。]+$", "", bare)
    return bare, normalize_guard(pairs)
