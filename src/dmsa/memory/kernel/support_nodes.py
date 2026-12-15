"""证据节点的统一编址: 事实、切片、原文行与断言在同一张依赖图里如何指称.

节点 ID 是带作用域的规范字符串, 字段之间用 U+001F 分隔:

- 事实: ``fact<US>scope<US>mid<US>body`` —— ``temporal_facts`` 的一行;
- 切片: ``chunk<US>scope<US>chunk_id`` —— ``chunks`` 的一行;
- 原文行: ``line<US>scope<US>mid<US>body`` —— 使用者消息里的一行。事实索引不收录、
  但原文明确表达了「某主体允许 / 要求什么」或「某主体已被取消 / 恢复」的句子按行
  编址 (见 :mod:`support_rules`); 因果引用的结论行也用它;
- 断言: ``claim<US>scope<US>claim_id`` —— 预留给条件化局部更新 (方向 01) 的断言。

ID 自带作用域, 所以跨仓库迁移登记的依赖边可以指向来源作用域里的节点; 解析时按节点
自己的作用域读取, 调用方只能得到自己作用域内的依据 (见 :mod:`support_state`)。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from dmsa.memory.coding.models import CodingMemoryValidationError

SEP = "\x1f"
KIND_FACT = "fact"
KIND_CHUNK = "chunk"
KIND_LINE = "line"
KIND_CLAIM = "claim"
KINDS = (KIND_FACT, KIND_CHUNK, KIND_LINE, KIND_CLAIM)
# 以 (消息 ID, 正文) 定位的两类节点。
LINE_KINDS = (KIND_FACT, KIND_LINE)


class SupportError(CodingMemoryValidationError):
    """依赖登记或状态解析的入参不合法 (跨作用域、节点不存在、版本超前等)."""


def require_scope(value: object, field: str = "scope") -> str:
    """校验作用域键: 非空文本且不含分隔符, 否则节点 ID 无法无歧义拆分."""
    if not isinstance(value, str) or not value.strip():
        raise SupportError(f"{field} must be nonempty text")
    if SEP in value or "\0" in value:
        raise SupportError(f"{field} must not contain the node separator or NUL")
    return value


def _require_key(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SupportError(f"{field} must be nonempty text")
    if SEP in value or "\0" in value:
        raise SupportError(f"{field} must not contain the node separator or NUL")
    return value


def _require_body(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SupportError("node body must be nonempty text")
    if "\0" in value:
        raise SupportError("node body must not contain NUL")
    return value


@dataclass(frozen=True)
class Node:
    """一个证据节点的引用; 同一节点只有一个规范 ID."""

    kind: str
    scope: str
    key: str
    body: str = ""

    def __post_init__(self) -> None:
        """拒绝未知类型、带分隔符的键, 以及只允许事实与原文行携带的正文."""
        if self.kind not in KINDS:
            raise SupportError("node kind must be fact, chunk, line or claim")
        require_scope(self.scope)
        _require_key(self.key, "node key")
        if self.kind in LINE_KINDS:
            _require_body(self.body)
            if "\n" in self.body or "\r" in self.body:
                raise SupportError("node body must be a single line")
        elif self.body:
            raise SupportError("only fact and line nodes carry a body")

    @classmethod
    def fact(cls, scope: str, mid: str, body: str) -> Node:
        """引用 ``temporal_facts`` 里的一行."""
        return cls(KIND_FACT, scope, mid, body)

    @classmethod
    def line(cls, scope: str, mid: str, body: str) -> Node:
        """引用使用者消息里的一行 (正文不带首尾空白)."""
        return cls(KIND_LINE, scope, mid, body)

    @classmethod
    def chunk(cls, scope: str, chunk_id: str) -> Node:
        """引用 ``chunks`` 里的一行."""
        return cls(KIND_CHUNK, scope, chunk_id)

    @property
    def id(self) -> str:
        """返回规范节点 ID."""
        head = f"{self.kind}{SEP}{self.scope}{SEP}{self.key}"
        return f"{head}{SEP}{self.body}" if self.kind in LINE_KINDS else head


def parse_node(value: str) -> Node:
    """把规范节点 ID 还原为引用; 格式不合法时抛 :class:`SupportError`."""
    if not isinstance(value, str):
        raise SupportError("node id must be text")
    parts = value.split(SEP)
    if len(parts) < 3 or parts[0] not in KINDS:
        raise SupportError("malformed node id")
    kind, scope, key = parts[0], parts[1], parts[2]
    anchored = kind in LINE_KINDS
    body = SEP.join(parts[3:]) if anchored else ""
    if (anchored and len(parts) < 4) or (not anchored and len(parts) != 3):
        raise SupportError("malformed node id")
    return Node(kind, scope, key, body)


def as_node(value: Node | str) -> Node:
    """接受引用对象或规范 ID, 统一成引用对象."""
    return value if isinstance(value, Node) else parse_node(value)


def node_id(value: Node | str) -> str:
    """返回引用对象或规范 ID 对应的规范 ID."""
    return as_node(value).id


def node_scope(node: str) -> str:
    """取出节点所在的作用域, 不做完整校验."""
    parts = node.split(SEP)
    return parts[1] if len(parts) >= 3 else ""


def slots(values: Sequence[object]) -> str:
    """返回 SQL ``IN (...)`` 里与参数个数相同的占位符 (调用方自己绑定参数)."""
    return ",".join("?" for _ in values)


def dumps_list(values: object) -> str:
    """把字符串列表存成紧凑 JSON (空列表存为空串, 便于 SQL 里直接判空)."""
    items = list(values) if isinstance(values, (list, tuple)) else []
    return json.dumps(items, ensure_ascii=False, separators=(",", ":")) if items else ""


def loads_list(value: object) -> tuple[str, ...]:
    """还原 :func:`dumps_list` 存下的列表; 解析失败按空列表处理."""
    if not value:
        return ()
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError):
        return ()
    return tuple(str(item) for item in parsed) if isinstance(parsed, list) else ()


# 句末标点: 01 的断言正文去掉了它, 事实行与切片里的整行带着它。
_TERMINAL = "。．.!！?？;； "


def claim_key(mid: str, body: str) -> tuple[str, str]:
    """断言的定位键: 去掉首尾空白与句末标点, 让 01 的断言、事实行与原文行对得上."""
    return mid, body.strip().rstrip(_TERMINAL)


@dataclass(frozen=True)
class ClaimRules:
    """方向 01 的可见断言整理后的形式 (见 :mod:`support_revision`); 全空表示没有断言可依.

    键是 (消息 ID, 正文) 的定位键 (:func:`claim_key`)。``hidden`` 是在该坐标下不可作的
    断言及其原因、取代它的断言; ``conditional`` 是带条件且可见的断言 —— 各有适用范围,
    不按同键最新取值被取代; ``restricted`` 是仍然有效但带例外残余的断言 (交付时加
    说明); ``known`` 是 01 登记过的全部断言。查询方法都先做键归一。
    """

    hidden: Mapping[tuple[str, str], tuple[str, tuple[str, ...]]] = field(default_factory=dict)
    conditional: frozenset[tuple[str, str]] = frozenset()
    restricted: frozenset[tuple[str, str]] = frozenset()
    known: frozenset[tuple[str, str]] = frozenset()

    def hidden_of(self, mid: str, body: str) -> tuple[str, tuple[str, ...]] | None:
        """这条断言在该坐标下不可作时返回 (原因, 取代它的断言), 否则返回 None."""
        return self.hidden.get(claim_key(mid, body))

    def is_conditional(self, mid: str, body: str) -> bool:
        """这条断言是否带条件且可见 (不参与同键取代)."""
        return claim_key(mid, body) in self.conditional

    def is_restricted(self, mid: str, body: str) -> bool:
        """这条断言是否仍然有效但带例外残余."""
        return claim_key(mid, body) in self.restricted

    def knows(self, mid: str, body: str) -> bool:
        """01 是否登记过这条断言."""
        return claim_key(mid, body) in self.known


def claim_reason(node: tuple[str, str], claims: ClaimRules | None) -> str:
    """有效判定的原因: 01 判这条断言带例外残余时记 restricted, 否则是普通的 supported."""
    if claims is not None and claims.is_restricted(*node):
        return "restricted"
    return "supported"
