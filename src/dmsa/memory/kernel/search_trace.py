"""本地诊断用的请求内轨迹，只接受切片编号与固定阶段名。"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    """快照表示该步骤剩余集合，单项事件只解释指定原件。"""

    stage: str
    ids: tuple[str, ...]
    reason: str = ""


_sink: ContextVar[list[list[Event]] | None] = ContextVar("trace_sink", default=None)
_active: ContextVar[list[Event] | None] = ContextVar("trace_search", default=None)


@contextmanager
def capture() -> Iterator[list[list[Event]]]:
    """仅供本地顺序回放，退出即解除捕获。"""
    traces: list[list[Event]] = []
    token = _sink.set(traces)
    try:
        yield traces
    finally:
        _sink.reset(token)


@contextmanager
def search() -> Iterator[None]:
    """隔离每次 Search，空结果也保留一个位置。"""
    sink = _sink.get()
    if sink is None:
        yield
        return
    events: list[Event] = []
    sink.append(events)
    token = _active.set(events)
    try:
        yield
    finally:
        _active.reset(token)


def mark(stage: str, ids: Iterable[str], reason: str = "") -> None:
    """记录阶段快照或拒绝原因。关闭时不遍历候选。"""
    if (events := _active.get()) is not None:
        if reason:
            # 原因事件只描述本次被拒的编号。把上一步的剩余集合并进来，
            # 会让诊断器把同批没有被拒的证据也归因到这个原因。
            events.append(Event(stage, tuple(sorted(set(ids))), reason))
            return
        events.append(
            Event(stage, tuple(ids) if stage.startswith("rank.") else tuple(sorted(ids)), reason)
        )
