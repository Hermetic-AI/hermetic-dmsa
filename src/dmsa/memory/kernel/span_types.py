"""原始证据定位的输入输出类型与状态码（方向 04 专用）。

三个模块共用的小叶子层：:class:`SpanAnchor` 是定位锚点，
:class:`SpanLocation` 是 03 与 05 直接消费的定位结果；``REASON_*`` 常量
区分拒绝原因，其中不可见、未知、已撤销分别对应 unauthorized /
source_missing / revoked，三者不得混用。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from dmsa.errors import MemoryLayerError

REASON_OK = "ok"
REASON_UNAUTHORIZED = "unauthorized"
REASON_REVOKED = "revoked"
REASON_MISSING = "source_missing"
REASON_DIGEST_MISMATCH = "digest_mismatch"
REASON_ANCHOR_MISSING = "anchor_missing"
REASON_AMBIGUOUS = "ambiguous"
REASON_BUDGET_INCOMPLETE = "budget_incomplete"
REASON_BUDGET_INSUFFICIENT = "budget_insufficient"

# 统一预算口径：(上限, 代价函数)；token 计数优先，其次字符数。
Budget = tuple[int, Callable[[str], int]]


class SourceSpanError(MemoryLayerError):
    """定位请求参数非法；与降级结果区分，降级不是异常。"""


@dataclass(frozen=True)
class SpanAnchor:
    """定位锚点：目标句逐字引文与可选的消歧提示。

    ``quote`` 允许兼容归一化匹配，交付始终逐字还原；``heading_hint`` 用于同名命中的小节
    消歧；``qualifiers`` 是调用方点名的必要限定句提示，只在目标句同小节
    内生效；``symbol`` 用于 Python 历史代码的符号定位（支持
    ``Class.method``）。``quote`` 与 ``symbol`` 至少提供一个。
    """

    quote: str = ""
    heading_hint: str = ""
    qualifiers: tuple[str, ...] = ()
    symbol: str = ""


@dataclass(frozen=True)
class SpanLocation:
    """一次定位结果：可核验区间、逐字片段与完整度标记。

    ``start``/``end`` 是原文左闭右开字符区间，``excerpt`` 恒等于
    ``text[start:end]``（拒绝结果两者均为 0 与空串）。``complete`` 表示
    目标句与全部必要限定都在预算内交付；``missing`` 列出已识别但未装进
    预算的必要限定；``candidates`` 只在歧义或预算不足时给出候选区间供
    03 复算；行号仅在代码符号定位时返回。
    """

    source_id: str
    revision: int
    start: int
    end: int
    excerpt: str
    complete: bool
    reason: str
    heading: str = ""
    qualifiers: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    candidates: tuple[tuple[int, int], ...] = ()
    symbol: str = ""
    first_line: int | None = None
    last_line: int | None = None
    required: tuple[tuple[int, int], ...] = ()
    target: tuple[int, int] | None = None


def refuse(source_id: str, revision: int, reason: str) -> SpanLocation:
    """拒绝结果：不返回正文与任何定位线索。"""
    return SpanLocation(source_id, revision, 0, 0, "", False, reason)


@dataclass(frozen=True)
class SpanSource:
    """05 固定的原件身份。digest 来自入库时的 bound_digest，epoch 是读取代次。"""

    scope: str
    source_id: str
    revision: int
    digest: str
    epoch: int


@dataclass(frozen=True)
class SpanPart:
    """05 按同一快照授权的连续片，start 是原件内偏移。"""

    source: SpanSource
    start: int
    text: str
    visible: bool = False
    revoked: bool = False


@dataclass(frozen=True)
class SpanOption:
    """03 按整体选择。required 含目标和所有不可拆限制语的原件区间。"""

    location: SpanLocation
    rendered: str
    chars: int
    tokens: int


@dataclass(frozen=True)
class SpanChoices:
    """短档为空表示无法安全缩短，长档也为空时禁止交付。"""

    reason: str
    short: SpanOption | None = None
    long: SpanOption | None = None
