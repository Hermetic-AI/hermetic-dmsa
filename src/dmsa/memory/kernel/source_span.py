"""方向 04 · 原始证据定位：在已授权原文中给出可核验的证据片段。

职责与边界
- 输入的原文必须已由调用方完成读取授权与版本可见性判断；本模块不访问
  文件系统、网络或实时仓库，不读取未写入系统的内容，历史代码只使用
  Add 时已保存的副本。
- 所有区间一律是原始 Python 字符串的左闭右开字符偏移；返回片段前按
  ``text[start:end] == excerpt`` 逐字核验，禁止 UTF-8 字节、行号或归一化
  文本坐标混用，行号只作为代码符号的附加元数据返回。
- 来源已撤销、不可见（含超出 ``known_rev`` 的未来版本）或未知（无正文）
  时，不返回任何原文或定位线索；摘要不匹配说明原文已变化，旧锚点位置
  一律作废，绝不把旧坐标套在新内容上。
- 定位失败时如实降级并说明原因（anchor_missing / ambiguous /
  budget_incomplete / budget_insufficient），不虚构位置，不把句子截成
  反义；分段始终整句粒度。

交接：03 与 05 直接消费 :class:`SpanLocation`。不可见、未知、已撤销
分别对应 unauthorized / source_missing / revoked。扩展与消歧算法见
:mod:`dmsa.memory.kernel.span_expand`，分段见
:mod:`dmsa.memory.kernel.span_segments`。
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable

from dmsa.memory.kernel.span_expand import find_all, prose_location, symbol_location
from dmsa.memory.kernel.span_segments import SpanSegmentError, segment_text
from dmsa.memory.kernel.span_types import (
    REASON_AMBIGUOUS,
    REASON_ANCHOR_MISSING,
    REASON_BUDGET_INCOMPLETE,
    REASON_BUDGET_INSUFFICIENT,
    REASON_DIGEST_MISMATCH,
    REASON_MISSING,
    REASON_OK,
    REASON_REVOKED,
    REASON_UNAUTHORIZED,
    Budget,
    SourceSpanError,
    SpanAnchor,
    SpanLocation,
    refuse,
)

__all__ = [
    "REASON_AMBIGUOUS",
    "REASON_ANCHOR_MISSING",
    "REASON_BUDGET_INCOMPLETE",
    "REASON_BUDGET_INSUFFICIENT",
    "REASON_DIGEST_MISMATCH",
    "REASON_MISSING",
    "REASON_OK",
    "REASON_REVOKED",
    "REASON_UNAUTHORIZED",
    "SourceSpanError",
    "SpanAnchor",
    "SpanLocation",
    "digest_text",
    "locate_span",
]


def digest_text(text: str) -> str:
    """原文身份摘要：UTF-8 编码上的 SHA-256 十六进制值。"""
    try:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    except UnicodeError as exc:
        raise SourceSpanError("text must be valid Unicode") from exc


def _require_text(value: object, field: str) -> None:
    """必填文本字段校验，拒绝空串与不可编码 Unicode。"""
    if not isinstance(value, str) or not value.strip():
        raise SourceSpanError(f"{field} must be nonempty text")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise SourceSpanError(f"{field} must be valid Unicode") from exc


def _budget(
    max_chars: int | None,
    token_count: Callable[[str], int] | None,
    max_tokens: int | None,
) -> Budget:
    """统一预算口径：token 计数优先，其次字符数；至少提供一个。"""
    if max_tokens is not None:
        if type(max_tokens) is not int or max_tokens < 1 or token_count is None:
            raise SourceSpanError("max_tokens requires a positive int and token_count")
        return max_tokens, token_count
    if max_chars is not None:
        if type(max_chars) is not int or max_chars < 1:
            raise SourceSpanError("max_chars must be a positive integer")
        return max_chars, len
    raise SourceSpanError("a budget is required: pass max_chars or max_tokens+token_count")


def _validate(
    text: str,
    source_id: str,
    revision: int,
    digest: str,
    anchor: SpanAnchor,
    known_rev: int | None,
) -> None:
    """入口参数校验；任何一项非法都抛出 :class:`SourceSpanError`。"""
    _require_text(source_id, "source_id")
    _require_text(digest, "digest")
    if type(revision) is not int or revision < 0:
        raise SourceSpanError("revision must be a non-negative integer")
    if known_rev is not None and (type(known_rev) is not int or known_rev < 0):
        raise SourceSpanError("known_rev must be a non-negative integer")
    if not isinstance(text, str):
        raise SourceSpanError("text must be a string")
    if not isinstance(anchor, SpanAnchor):
        raise SourceSpanError("anchor must be a SpanAnchor")
    for name, value in (
        ("quote", anchor.quote),
        ("heading_hint", anchor.heading_hint),
        ("symbol", anchor.symbol),
    ):
        if not isinstance(value, str):
            raise SourceSpanError(f"anchor {name} must be a string")
    for hint in anchor.qualifiers:
        if not isinstance(hint, str):
            raise SourceSpanError("anchor qualifiers must be strings")
    if not (anchor.quote.strip() or anchor.symbol.strip()):
        raise SourceSpanError("anchor needs a quote or a symbol")


def locate_span(
    text: str,
    *,
    source_id: str,
    revision: int,
    digest: str,
    anchor: SpanAnchor,
    visible: bool = True,
    revoked: bool = False,
    known_rev: int | None = None,
    max_chars: int | None = None,
    token_count: Callable[[str], int] | None = None,
    max_tokens: int | None = None,
) -> SpanLocation:
    """在已授权原文中定位目标句及必要限定，返回可核验区间。

    参数：
        text: 已获读取授权的原始文本；历史代码用 Add 时保存的副本。
        source_id / revision: 来源标识与版本，仅原样回传用于追溯。
        digest: 期望的原文摘要（:func:`digest_text` 的输出）；不一致时
            拒绝返回任何位置，防止旧锚点套在新内容上。
        anchor: 定位锚点与消歧提示，见 :class:`SpanAnchor`。
        visible: 调用方声明的读取授权；False 时不返回正文与线索。
        revoked: 来源已撤销；True 时不返回正文，与不可见区分。
        known_rev: 已知版本上限；``revision`` 超出时按未来版本拒绝。
        max_chars: 片段字符预算；与 token 预算至少提供一个。
        token_count / max_tokens: token 计数器与预算，同时提供时优先。

    返回 :class:`SpanLocation`。请求参数非法抛出
    :class:`SourceSpanError`；来源不可达或定位失败则返回带 ``reason``
    的降级结果，不抛异常。
    """
    _validate(text, source_id, revision, digest, anchor, known_rev)
    budget = _budget(max_chars, token_count, max_tokens)
    if not text.strip():
        return refuse(source_id, revision, REASON_MISSING)
    if revoked:
        return refuse(source_id, revision, REASON_REVOKED)
    if not visible or (known_rev is not None and revision > known_rev):
        return refuse(source_id, revision, REASON_UNAUTHORIZED)
    if digest_text(text) != digest:
        return refuse(source_id, revision, REASON_DIGEST_MISMATCH)
    try:
        segments = segment_text(text)
    except SpanSegmentError:
        return refuse(source_id, revision, REASON_MISSING)
    quote = anchor.quote.strip()
    if quote:
        occurrences = find_all(text, quote)
        if occurrences:
            return prose_location(
                text, segments, occurrences, anchor, budget,
                source_id=source_id, revision=revision,
            )
    if anchor.symbol.strip():
        return symbol_location(text, anchor, budget, source_id=source_id, revision=revision)
    return refuse(source_id, revision, REASON_ANCHOR_MISSING)
