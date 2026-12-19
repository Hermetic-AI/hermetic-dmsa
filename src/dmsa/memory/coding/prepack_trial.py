"""两次只读检索之间做本机精排，禁止在数据库事务内调用模型。"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from dmsa.errors import ConfigError
from dmsa.memory.kernel.search_trace import mark

Entry = tuple[str, float, Mapping[str, object]]


@dataclass
class Window:
    """只在本次离线回放内保留候选，禁止序列化到轨迹。"""

    depth: int
    identity: tuple[str, str] = field(default=("", ""), repr=False)
    groups: tuple[tuple[str, ...], ...] = ()
    texts: tuple[str, ...] = field(default=(), repr=False)
    permutation: tuple[int, ...] = ()
    state: str = "idle"


_active: ContextVar[Window | None] = ContextVar("prepack_trial", default=None)


@contextmanager
def window(plan: Window) -> Iterator[None]:
    """隔离每次捕获及复核。"""
    if plan.depth not in (12, 20):
        raise ConfigError("精排候选数必须是 12 或 20")
    token = _active.set(plan)
    try:
        yield
    finally:
        _active.reset(token)


def reorder(scope: str, query: str, ranked: list[Entry]) -> list[Entry]:
    """仅调整通过校验且分差小的同源组，二次读取有变化即放弃。"""
    plan = _active.get()
    if plan is None or len(ranked) < 2:
        return ranked
    if abs(ranked[0][1] - ranked[1][1]) > 0.05 * max(abs(ranked[0][1]), 1e-12):
        return ranked
    groups: dict[str, list[Entry]] = {}
    for entry in ranked:
        if entry[2].get("diagnostic_only"):
            break
        key = str(entry[2]["message_id"])
        if key not in groups and len(groups) == plan.depth:
            break
        groups.setdefault(key, []).append(entry)
    if len(groups) < 2:
        return ranked
    items = list(groups.values())
    ids = tuple(tuple(e[0] for e in group) for group in items)
    texts = tuple("\n".join(str(e[2]["text"]) for e in group) for group in items)
    if plan.state == "idle":
        plan.identity = (scope, query)
        plan.groups = ids
        plan.texts = texts
        plan.state = "captured"
        return ranked
    if (
        plan.state != "ready"
        or plan.identity != (scope, query)
        or plan.groups != ids
        or plan.texts != texts
        or any(type(i) is not int for i in plan.permutation)
        or sorted(plan.permutation) != list(range(len(groups)))
    ):
        plan.state = "discarded"
        return ranked
    flat = [e for i in plan.permutation for e in items[i]]
    result = [(entry[0], ranked[j][1], entry[2]) for j, entry in enumerate(flat)]
    plan.state = "applied"
    mark("rank.prepack", (e[0] for e in result))
    return result + ranked[len(flat) :]
