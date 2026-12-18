"""接入方向 01 的可见断言: 事实行与原文行在 (有效日, 已知版本, 查询语境) 下是否仍可作现状.

01 负责条件化局部更新的写入与可见性判定; 本模块只做接线, 不重复它的算法:

1. 把查询原文解析成语境 guard (01 的 ``extract_guards``, 例如「工作日 …?」→
   ``day_class=workday``); 解析不出就是空语境, 不按语境排除任何断言。有效日能确定
   的维度 (月份) 一并进入语境: 「仅 4 月」这类按条件表达的例外, 在 4 月的日期上才成立;
2. 向 :func:`visible_claims` 要出可见的断言, 向 :func:`revision_changes` 要出覆盖事件,
   整理成判定直接使用的 :class:`ClaimRules`。

01 的接口按**不带日期**调用 (保守: 例外只标注、不隐藏一般规则), 日期逻辑在这里补齐:
断言自身的生效区间、取代它的新断言是否已生效、带真实起止日期的例外是否落在当天。
否则只要带着日期去问, 01 就把没有结束日期的例外一律当作在窗口内, 一般规则在所有
其他坐标上都被藏掉。

01 的模块不在、库里没有断言、或连接只读时返回空规则, 读取路径与未接线时完全一致。
调用方只在 ``SearchPolicy.scope_revision`` 打开时才走到这里: 05 单独打开时不读 01 的
任何表。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from dmsa.memory.kernel.support_nodes import ClaimRules, Node, claim_key, slots
from dmsa.observability import get_logger

if TYPE_CHECKING:
    from dmsa.memory.kernel.scope_revision import ClaimView

_logger = get_logger("dmsa.memory.kernel.support_revision")

Guard = tuple[tuple[str, str], ...]
# 一次读取 01 的结果: (语境下可见, 不带语境可见, 覆盖事件)。
Read = tuple[Sequence["ClaimView"], Sequence["ClaimView"], Sequence[dict[str, Any]]]
# 连接只读或被别的写入方锁住时, 01 的读取接口建表会失败; 这些关键字之外的故障照常上抛。
_SOFT_FAILURES = ("readonly", "locked", "busy")
_REPLACE, _RETRACT, _EXCEPT = "REPLACE", "RETRACT", "EXCEPT"


def query_context(query: str) -> Guard:
    """把查询原文解析成 01 的语境 guard; 英文查询走英文词表, 文法不认识这句话时返回空语境."""
    if not query:
        return ()
    try:
        from dmsa.memory.adapters.claim_english import english
        from dmsa.memory.adapters.claim_english import extract_guards as english_guards
        from dmsa.memory.adapters.claim_patterns import extract_guards
    except ImportError:  # 01 未交付的副本里没有条件文法。
        return ()
    if english(query):
        return english_guards(query, month_from_date=False)[0]
    return extract_guards(query, month_from_date=False)[0]


def context_for(day: str, guard: Guard) -> Guard:
    """合并有效日与查询原文给出的语境; 查询里明确说出的维度优先于日期推出的."""
    pairs: dict[tuple[str, str], str] = {}
    if len(day) >= 10:
        pairs[("month", day[5:7])] = day[5:7]
    for key, value in guard:
        pairs[key, value] = value
    return tuple(pairs)


def _present(db: sqlite3.Connection) -> bool:
    """库里是否已经有 01 的断言表 (首次写入时才建; 读取不替它建表)."""
    return (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scope_claims'"
        ).fetchone()
        is not None
    )


def managed_bodies(
    db: sqlite3.Connection, scope: str, mids: Sequence[str]
) -> dict[str, set[str]]:
    """返回这些消息里被 01 登记过断言的正文 (定位键), 供闸门把它们当作要核对的行."""
    if not mids or not _present(db):
        return {}
    bodies: dict[str, set[str]] = {}
    for row in db.execute(
        f"SELECT mid,body FROM scope_claims WHERE user_id=? AND mid IN ({slots(mids)})",
        (scope, *mids),
    ).fetchall():
        key = claim_key(str(row["mid"]), str(row["body"]))
        bodies.setdefault(key[0], set()).add(key[1])
    return bodies


def _in_window(claim: Mapping[str, Any], day: str) -> bool:
    """断言在 ``day`` 是否处于生效区间内 (左闭右开, 空串表示无界)."""
    start, end = str(claim["valid_from"]), str(claim["valid_to"])
    return (not start or day >= start) and (not end or day < end)


def _reason(op: str) -> str:
    return "superseded" if op == _REPLACE else "revoked"


def _rules(
    scope: str,
    shown: Sequence[ClaimView],
    broad: Sequence[ClaimView],
    events: Sequence[dict[str, Any]],
    day: str,
) -> ClaimRules:
    """把 01 的可见断言与覆盖事件整理成规则 (键统一用定位键)."""
    shown_keys = {claim_key(c.mid, c.body) for c in shown}
    # 语境视图已按日过滤，保留无条件视图用于识别不应回流的原文。
    live = {claim_key(c.mid, c.body) for c in shown if _in_effect(c, day)}
    hidden: dict[tuple[str, str], tuple[str, tuple[str, ...]]] = {}
    for event in events:
        old = event["old"]
        if old is None:
            continue
        key = claim_key(str(old["mid"]), str(old["body"]))
        new = event["new"]
        successors = (
            (Node.fact(scope, str(new["mid"]), str(new["body"])).id,) if new else ()
        )
        if event["op"] in (_REPLACE, _RETRACT):
            if new is None or _in_window(new, day):
                hidden[key] = (_reason(str(event["op"])), successors)
        elif (
            event["op"] == _EXCEPT
            and new is not None
            and not new["guard"]
            and (new["valid_from"] or new["valid_to"])
            and _in_window(new, day)
        ):
            # 带真实起止日期、且不带其他条件的例外: 日期落在窗口内, 一般规则在此不作现状。
            # 按条件表达的例外 (如「仅北京 4 月」) 由 01 按语境判定, 日期不能单独确定。
            hidden[key] = ("excepted", successors)
    for claim in broad:
        if not _in_effect(claim, day):
            hidden.setdefault(claim_key(claim.mid, claim.body), ("outside_validity", ()))
    for key in shown_keys - live:
        hidden.setdefault(key, ("outside_validity", ()))
    for key in {claim_key(c.mid, c.body) for c in broad} - shown_keys:
        # 仍然有效, 但与查询语境同维度异值: 不适用于这次提问。
        hidden.setdefault(key, ("context", ()))
    return ClaimRules(
        hidden,
        frozenset(claim_key(c.mid, c.body) for c in shown if c.guard) & live,
        frozenset(claim_key(c.mid, c.body) for c in shown if c.restricted_by) & live,
        frozenset(shown_keys | hidden.keys()),
    )


def _read(db: sqlite3.Connection, scope: str, rev: int, context: Guard, day: str) -> Read | None:
    """调用 01 的读取接口, 返回 (语境下可见, 不带语境可见, 覆盖事件).

    没有断言可依时返回 None: 01 的模块不在、库里还没有断言表、或连接只读 / 被锁。
    """
    try:
        from dmsa.memory.kernel.scope_revision import revision_changes, visible_claims
    except ImportError:  # 01 未交付的副本。
        return None
    if not _present(db):
        return None
    try:
        shown = visible_claims(db, scope, known_rev=rev, context=context, valid_at=day)
        broad = visible_claims(db, scope, known_rev=rev)
        events = revision_changes(db, scope, until_revision=rev)
    except sqlite3.OperationalError as exc:
        if not any(mark in str(exc).lower() for mark in _SOFT_FAILURES):
            raise
        _logger.warning(
            "claim rules not applied", scope=scope, error_type=type(exc).__name__
        )
        return None
    return shown, broad, events


def _in_effect(claim: ClaimView, day: str) -> bool:
    return (not claim.valid_from or day >= claim.valid_from) and (
        not claim.valid_to or day < claim.valid_to
    )


def visible_claims_for(
    db: sqlite3.Connection, scope: str, day: str, rev: int, guard: Guard
) -> list[ClaimView]:
    """01 在该坐标下可见、且处于生效区间的断言; 没有断言可依时返回空列表."""
    read = _read(db, scope, rev, context_for(day, guard), day)
    return [claim for claim in read[0] if _in_effect(claim, day)] if read else []


def claim_rules(db: sqlite3.Connection, scope: str, day: str, rev: int, guard: Guard) -> ClaimRules:
    """返回 01 的断言在该坐标下整理好的规则; 没有断言可依时返回空规则."""
    read = _read(db, scope, rev, context_for(day, guard), day)
    return _rules(scope, *read, day) if read else ClaimRules()


__all__ = ["claim_rules", "managed_bodies", "query_context", "visible_claims_for"]
