"""子问题规格的领域词典: 从查询认出要回答的「成分」, 补成 03 的子问题面.

查询词只是问题的一半。「北京 4 月国内差旅住宿上限是多少」要回答的是: 数额是多少、有没有
更窄的例外或限制、期限到哪天。03 的覆盖贪心按子问题算增益, 只有查询词时, 一条同词却
没有数额的句子与一条带数额的句子得分相同; 中文问英文记 (或反过来) 时查询词一条都对不上,
等于没有规格。这里用一张只含通用成分词 (数额、期限、例外) 的小词典把答案成分补成子问题
面: 查询里出现成分的问法 (上限 / limit / 多少) 时, 候选正文里出现任一同义说法就算覆盖了
这个成分。问数额或期限的问题同时把「例外与限制」算作子问题 —— 规则的答案离不开它的
边界 (「这条规则不适用于境外」)。

词典只收不会被常见词吃掉的子串: 不收单独的「元」(元素、单元)、cap (escape)、fee
(coffee)、due (schedule)。它不含任何具体地名、表名或金额; 模型提名的规格是另一条路
(见共用的模型实验协议), 不在这里。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from dmsa.memory.kernel.evidence_models import FacetSpec

ASCII_WORD = re.compile(r"[A-Za-z]")


@dataclass(frozen=True)
class Component:
    """一个答案成分: ``cues`` 是查询里的问法, ``marks`` 是证据正文里的说法."""

    name: str
    label: str
    cues: tuple[str, ...]
    marks: tuple[str, ...]

    def asked_by(self, query: str) -> bool:
        """查询是不是在问这个成分: 中文问法按子串, 英文问法按整词 (不区分大小写)."""
        folded = query.casefold()
        for cue in self.cues:
            if ASCII_WORD.search(cue):
                if re.search(rf"(?<![A-Za-z]){re.escape(cue)}(?![A-Za-z])", folded):
                    return True
            elif cue in query:
                return True
        return False


AMOUNT = Component(
    "amount",
    "数额",
    (
        "上限", "额度", "限额", "预算", "金额", "价格", "费用", "标准", "多少", "几块", "几元",
        "limit", "limits", "cap", "budget", "allowance", "quota", "amount", "price", "cost",
        "fee", "rate", "how much", "how many", "standard",
    ),
    (
        "¥", "￥", "$", "€", "yuan", "cny", "rmb", "usd", "dollar", "euro", "limit", "budget",
        "allowance", "quota", "cap ", "上限", "额度", "限额", "预算", "金额", "价格", "标准",
    ),
)
VALIDITY = Component(
    "validity",
    "期限",
    (
        "有效期", "有效", "到期", "截止", "过期", "期限", "valid", "until", "expire", "expiry",
        "deadline", "due",
    ),
    ("until", "expire", "expiry", "deadline", "有效期", "到期", "截止", "过期", "期限"),
)
EXCEPTION = Component(
    "exception",
    "例外与限制",
    ("例外", "除外", "不适用", "限制", "except", "only", "unless", "not apply"),
    (
        "only",
        "except",
        "does not apply",
        "do not apply",
        "not apply",
        "unless",
        "limited to",
        "仅",
        "只限",
        "只针对",
        "例外",
        "除外",
        "不适用",
    ),
)
COMPONENTS: tuple[Component, ...] = (AMOUNT, VALIDITY, EXCEPTION)
# 问这些成分时, 例外与限制也是子问题的一部分。不收「special / 特殊」这类只提示「有例外」
# 的说法: 问数额时要的是例外的数额 (「乙表上限 650」), 不是「北京适用特殊表」这句话。
BRINGS_EXCEPTIONS = ("amount", "validity")


def _marks(words: Sequence[str]) -> tuple[str, ...]:
    """英文说法给出几种大小写写法 (03 按正文逐字匹配), 中文说法原样."""
    found: list[str] = []
    for word in words:
        if ASCII_WORD.search(word):
            found.extend((word, word.capitalize(), word.upper()))
        else:
            found.append(word)
    return tuple(dict.fromkeys(found))


def components(
    query: str, dictionary: Sequence[Component] = COMPONENTS
) -> tuple[FacetSpec, ...]:
    """查询里问到 (或按惯例随之而来) 的答案成分, 各成一个子问题面.

    查询没有问到任何成分时返回空, 规格退回只有查询词; ``dictionary`` 可换成领域自己的
    一张表 (传入空序列即关闭词典)。
    """
    asked = {component.name for component in dictionary if component.asked_by(query)}
    if asked & set(BRINGS_EXCEPTIONS):
        asked.add("exception")
    specs: list[FacetSpec] = []
    for component in dictionary:
        if component.name in asked:
            specs.append(
                FacetSpec(component.name, keywords=_marks(component.marks), label=component.label)
            )
    return tuple(specs)


__all__ = [
    "AMOUNT",
    "BRINGS_EXCEPTIONS",
    "COMPONENTS",
    "EXCEPTION",
    "VALIDITY",
    "Component",
    "components",
]
