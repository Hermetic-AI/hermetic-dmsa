"""相似去重前的更正保护: 实质性修订与金额差异不得被当作重复丢弃.

对应开发手册 01 方向「先留住容易漏掉的更正」: 在写入门控判为 redundant
之后、落盘之前, 用句中写明的更正词 (改为/不再/作废等) 与金额差异识别
实质性更正; 只差一个数值也可能是新规则. 疑问与不确定语气不算更正,
避免把询问也救回. 不整体关闭相似去重.
"""

from __future__ import annotations

import re

from dmsa.memory.adapters.claim_patterns import AMOUNT_RE, negated_value, signals

__all__ = ["amounts_differ", "has_amount", "has_substantive_correction"]


def has_amount(text: str) -> bool:
    """文本是否含金额数值; 供「只差一个数值也可能是新规则」的去重救援."""
    return AMOUNT_RE.search(text) is not None


def amounts_differ(new_text: str, old_text: str) -> bool:
    """两边都含金额且数值集合不同: 视为实质性修订而非重复表述."""
    new_amounts = {match.group(0) for match in AMOUNT_RE.finditer(new_text)}
    old_amounts = {match.group(0) for match in AMOUNT_RE.finditer(old_text)}
    return bool(new_amounts) and bool(old_amounts) and new_amounts != old_amounts


def has_substantive_correction(text: str) -> bool:
    """是否包含实质性更正信号, 供写入门控在相似去重前保护更正消息.

    只认句中写明的更正词、否定指向与撤回词; 疑问与不确定语气不算,
    避免把询问也当更正救回.
    """
    for clause in re.split(r"[。！？\n,，;；]", text):
        flags = signals(clause)
        if flags["uncertain"] or flags["question"]:
            continue
        if flags["replace"] or flags["retract"]:
            return True
        if negated_value(clause):
            return True
    return False
