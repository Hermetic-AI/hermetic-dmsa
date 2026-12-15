"""闸门结果的行级交付: 过期行离开正文, 其余行保持逐字可核验.

来源头里的 ``chars=起:止`` 必须精确指向交付的正文 (原始证据定位的口径), 所以处理
过期行时不在正文区插标注, 而是:

- 过期行都在头部或尾部 (保留下来的行连成一段): 收窄为这一段的子区间, 正文逐字不变;
- 过期行夹在中间: 就地换成一句不含原话的说明, 其余行逐字保留。只有这一种不再逐字
  可核验 —— 是刻意不交付过期原话的代价, 历史视图仍能取回原文;
- 争议行照常交付, 说明放在来源头一侧 (见 :mod:`support_gate`)。

过期原话不重复出现在任何说明里: 只要它还在交付内容中, 下游就可能把它当成现状。
"""

from __future__ import annotations

from collections.abc import Mapping

from dmsa.memory.kernel.support_eval import SupportState
from dmsa.memory.kernel.support_rules import line_offsets
from dmsa.memory.kernel.support_state import SupportVerdict

STALE = (SupportState.WITHDRAWN, SupportState.PENDING)
WITHDRAWN_NOTE = "[no longer current: line omitted]"
PENDING_NOTE = "[support pending: line omitted]"


def trimmed(
    text: str, verdicts: Mapping[str, SupportVerdict]
) -> tuple[int, int, str] | None:
    """按逐行判定改写一条切片正文, 返回 (起始, 结束, 新正文); 无需改写时返回 None.

    ``verdicts`` 以行文字为键; 没有判定的行按现状处理。返回的区间相对原正文,
    ``结束`` 指向原正文被替换部分的末尾, 供调用方换算成消息里的绝对区间。
    """
    lines = line_offsets(text)

    def stale(index: int) -> bool:
        verdict = verdicts.get(lines[index][2])
        return verdict is not None and verdict.state in STALE

    dropped = [index for index in range(len(lines)) if lines[index][2] and stale(index)]
    if not dropped:
        return None
    kept = [index for index in range(len(lines)) if lines[index][2] and not stale(index)]
    if not kept:
        return None
    if not any(stale(index) for index in range(kept[0], kept[-1] + 1)):
        start, end = lines[kept[0]][0], lines[kept[-1]][1]
        if start == 0 and end >= len(text.rstrip("\r\n")):
            return None
        return start, end, text[start:end]
    pieces = []
    for index, (start, end, line) in enumerate(lines):
        if stale(index):
            note = PENDING_NOTE if verdicts[line].state == SupportState.PENDING else WITHDRAWN_NOTE
            pieces.append(note)
        else:
            pieces.append(text[start:end])
    return 0, len(text), "\n".join(pieces)


__all__ = ["PENDING_NOTE", "STALE", "WITHDRAWN_NOTE", "trimmed"]
