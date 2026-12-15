"""受影响集合内的重新推导 (纯逻辑): 增量同步把局部的结论重新算到不动点.

整图的最小不动点在 :mod:`support_eval` (读取路径) 与 :mod:`support_rebuild` (独立全量
重算) 各有一套实现; 这里是第三套 —— 只针对「受影响集合」: 集合内的结论先一律按「待补」
重置, 再用工作列表按组重新推导, 集合外的前提与来源根沿用增量索引里已存的结果。按组
判定的规则 (组内全必需、组间任选、直接撤销与并列矛盾优先) 是规格本身, 三处共用
:func:`dmsa.memory.kernel.support_eval.derive` 这同一个纯函数。

只有状态或依据集合发生变化的节点才继续向下唤醒; 循环引用在重置后不能自证 (必须靠
集合外的有效前提撑住); 重复入队由队列去重吸收。
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping

from dmsa.memory.kernel.support_eval import Graph, SupportState, derive
from dmsa.memory.kernel.support_progress_store import CurrentState

# 自身判定允许被依赖组改写的两种状态 (撤销与争议不可改写)。
OPEN = (SupportState.SUPPORTED, SupportState.PENDING)


def edges(graph: Graph, affected: set[str]) -> tuple[dict[str, list[str]], set[str]]:
    """返回受影响集合内的反向边 (成员 → 结论) 与集合外的前提、来源根."""
    reverse: dict[str, list[str]] = {}
    outside: set[str] = set()
    for conclusion, groups in graph.groups.items():
        for group in groups:
            for member in (*group.premises, *group.extra_roots):
                if member in affected:
                    reverse.setdefault(member, []).append(conclusion)
                else:
                    outside.add(member)
    return reverse, outside


def settle(
    graph: Graph,
    affected: set[str],
    stored: Mapping[str, CurrentState],
    outside: set[str],
    reverse: Mapping[str, list[str]],
) -> tuple[dict[str, SupportState], dict[str, tuple[str, ...]]]:
    """集合内的结论重置为待补后用工作列表重新推导; 返回每个节点的状态与当前完整的组号.

    ``stored`` 必须含有 ``outside`` 里每个节点的索引行 (调用方事先核对)。
    """
    states: dict[str, SupportState] = {node: SupportState(stored[node].state) for node in outside}
    complete: dict[str, tuple[str, ...]] = {}
    for node in affected:
        intrinsic = graph.intrinsic[node]
        pending = graph.groups.get(node) and intrinsic.state in OPEN
        states[node] = SupportState.PENDING if pending else intrinsic.state
    queue = deque(sorted(node for node in affected if graph.groups.get(node)))
    queued = set(queue)
    while queue:
        node = queue.popleft()
        queued.discard(node)
        state, done = derive(node, graph, states)
        if states[node] == state and complete.get(node, ()) == done:
            continue
        states[node], complete[node] = state, done
        for conclusion in reverse.get(node, ()):
            if conclusion not in queued:
                queue.append(conclusion)
                queued.add(conclusion)
    return states, complete


__all__ = ["OPEN", "edges", "settle"]
