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
import json
from collections.abc import Callable
from dataclasses import replace

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.span_boundaries import normalized_spans
from dmsa.memory.kernel.span_expand import prose_location, symbol_location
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
    SpanChoices,
    SpanLocation,
    SpanOption,
    SpanPart,
    SpanSource,
    refuse,
)
from dmsa.memory.kernel.support_locate import _locate_verified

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
    "bound_digest",
    "digest_text",
    "locate_span",
    "span_choices",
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
        occurrences = normalized_spans(text, quote)
        if occurrences:
            return prose_location(
                text,
                segments,
                occurrences,
                anchor,
                budget,
                source_id=source_id,
                revision=revision,
            )
    if anchor.symbol.strip():
        return symbol_location(text, anchor, budget, source_id=source_id, revision=revision)
    return refuse(source_id, revision, REASON_ANCHOR_MISSING)


def bound_digest(scope: str, source_id: str, revision: int, text: str) -> str:
    """05 写入时固定原件、权限域和版本的联合摘要；读取时不能从候选片生成期望值。"""
    for name, value in (("scope", scope), ("source_id", source_id), ("text", text)):
        _require_text(value, name)
    if type(revision) is not int or revision < 0:
        raise SourceSpanError("invalid source revision")
    return digest_text(json.dumps([scope, source_id, revision, text], ensure_ascii=False))


def span_choices(
    source: SpanSource,
    parts: tuple[SpanPart, ...],
    query: str,
    *,
    scope: str,
    epoch: int,
    known_rev: int | None = None,
    max_chars: int = 600,
    prefix: Callable[[SpanLocation], str] | None = None,
    token_count: Callable[[str], int] = estimate_tokens,
) -> SpanChoices:
    """仅合并同一授权快照的原件片段，按绝对坐标去重，缺口、过期和不一致均不交付。

    max_chars 限短档正文。prefix 由 03/05 提供实际头、分隔符与说明；
    两档成本均按整条渲染结果计算，调用方按剩余总预算整体选择或舍弃。
    """
    _budget(max_chars, None, None)
    if not source.scope or source.scope != scope or not source.source_id:
        return SpanChoices(REASON_UNAUTHORIZED)
    if (
        type(epoch) is not int
        or type(source.epoch) is not int
        or type(source.revision) is not int
        or source.epoch != epoch
        or not 0 <= source.revision <= epoch
        or (known_rev is not None and (type(known_rev) is not int or source.revision > known_rev))
    ):
        return SpanChoices("stale_snapshot")
    if not isinstance(source.digest, str) or not source.digest.strip():
        return SpanChoices("digest_missing")
    if not parts:
        return SpanChoices(REASON_MISSING)
    for part in parts:
        if part.revoked is not False:
            return SpanChoices(REASON_REVOKED)
        if part.visible is not True or part.source.scope != scope:
            return SpanChoices(REASON_UNAUTHORIZED)
        # dataclass 的值相等会把 True、1.0 与版本 1 混同，逐片检查类型。
        if (
            type(part.source.revision) is not int
            or type(part.source.epoch) is not int
            or part.source != source
        ):
            return SpanChoices("source_mismatch")
        if type(part.start) is not int or not isinstance(part.text, str) or not part.text:
            return SpanChoices("context_missing")
    pieces: list[str] = []
    end = 0
    for part in sorted(parts, key=lambda p: p.start):
        if not 0 <= part.start <= end:
            return SpanChoices("context_missing")
        if part.start + len(part.text) > end:
            pieces.append(part.text[end - part.start :])
            end = part.start + len(part.text)
    text = "".join(pieces)
    if any(text[p.start : p.start + len(p.text)] != p.text for p in parts):
        return SpanChoices("overlap_mismatch")
    # 损坏的原件属于读失败。不能让编码异常击穿整次 Search 或回到单片路径。
    try:
        actual = bound_digest(scope, source.source_id, source.revision, text)
    except SourceSpanError:
        return SpanChoices(REASON_DIGEST_MISMATCH)
    if actual != source.digest:
        return SpanChoices(REASON_DIGEST_MISMATCH)
    location = _locate_verified(text, query, source.source_id, source.revision, len(text))
    if not location.complete:
        return SpanChoices(location.reason)

    def option(found: SpanLocation) -> SpanOption:
        rendered = (prefix(found) if prefix else "") + found.excerpt
        return SpanOption(found, rendered, len(rendered), token_count(rendered))

    long = option(replace(location, start=0, end=len(text), excerpt=text))
    if len(location.excerpt) == len(text):
        return SpanChoices("no_safe_shortening", long=long)
    if len(location.excerpt) > max_chars:
        return SpanChoices(REASON_BUDGET_INCOMPLETE, long=long)
    return SpanChoices(REASON_OK, option(location), long)
