"""把同一历史测试、同一调用位置的两个实测目的地绑定到原测试消息。"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

PREFIX = "[pytest-dispatch/v1]\n"
_NAME = r"[A-Za-z_]\w*"
_HASH = re.compile("[a-f0-9]{64}")
_REV = re.compile("(?:[a-f0-9]{40}|[a-f0-9]{64})")


def _file(name: str) -> bool:
    path = PurePosixPath(name)
    return (
        bool(re.fullmatch(r"[\w./-]+\.py", name))
        and path.as_posix() == name
        and not path.is_absolute()
        and ".." not in path.parts
    )


@dataclass(frozen=True)
class DispatchTarget:
    """一次有参数名、实测行号和源码原文的函数到达记录。"""

    path: str
    symbol: str
    parameter: str
    line: int
    quote: str

    def valid(self) -> bool:
        """限制路径、参数名与单行引文的长度和语法。"""
        return bool(
            _file(self.path)
            and re.fullmatch(rf"{_NAME}(?:\.{_NAME})+", self.symbol)
            and re.fullmatch(r"[\w.:-]{1,100}", self.parameter)
            and type(self.line) is int
            and 0 < self.line <= 10000000
            and 0 < len(self.quote) <= 180
            and self.quote.isprintable()
        )


@dataclass(frozen=True)
class DispatchHop:
    """同一样本在目标方法内直接调用的本类辅助方法。"""

    caller: str
    call_line: int
    target: DispatchTarget


@dataclass(frozen=True)
class Dispatch:
    """记录由有权运行历史测试的工具提供，检索服务只解析数据。"""

    source: str
    revision: str
    node: str
    caller: str
    line: int
    targets: tuple[DispatchTarget, DispatchTarget]
    helpers: tuple[DispatchHop, ...] = ()

    def encode(self) -> str:
        """生成可作为一条 tool 消息提交的回执。"""
        return PREFIX + json.dumps(asdict(self), ensure_ascii=False, separators=(",", ":"))


def parse_dispatch(text: str) -> Dispatch | None:
    """核对记录形状、节点与位置，排除歧义和截断。"""
    if not text.startswith(PREFIX) or len(text) > 1800:
        return None
    try:
        data = json.loads(text[len(PREFIX) :])
        left, right = (DispatchTarget(**row) for row in data.pop("targets"))
        helpers = tuple(
            DispatchHop(
                target=DispatchTarget(**row["target"]),
                caller=row["caller"],
                call_line=row["call_line"],
            )
            for row in data.pop("helpers", [])
        )
        event = Dispatch(**data, targets=(left, right), helpers=helpers)
        file, sep, name = event.node.partition("::")
        if not (
            _HASH.fullmatch(event.source)
            and _REV.fullmatch(event.revision)
            and _file(file)
            and sep
            and re.fullmatch(rf"(?:{_NAME}::)?test_\w+", name)
            and _file(event.caller)
            and type(event.line) is int
            and event.line > 0
        ):
            return None
        if not all(t.valid() for t in event.targets) or len({h.caller for h in helpers}) != len(
            helpers
        ):
            return None
        for hop in helpers:
            child = hop.target
            if not (
                child.valid()
                and type(hop.call_line) is int
                and 0 < hop.call_line <= 10000000
                and any(
                    t.path == child.path
                    and t.parameter == child.parameter
                    and hop.caller == t.symbol
                    and child.symbol != t.symbol
                    and child.symbol.rpartition(".")[0] == t.symbol.rpartition(".")[0]
                    for t in event.targets
                )
            ):
                return None
        if (
            left.path == right.path
            or left.parameter == right.parameter
            or left.symbol.rsplit(".", 1)[-1] != right.symbol.rsplit(".", 1)[-1]
        ):
            return None
        targets = (left, right) if left.path < right.path else (right, left)
        return Dispatch(
            event.source,
            event.revision,
            event.node,
            event.caller,
            event.line,
            targets,
            tuple(sorted(helpers, key=lambda h: h.caller)),
        )
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return None
