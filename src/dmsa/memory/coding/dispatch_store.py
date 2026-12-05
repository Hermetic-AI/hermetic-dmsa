"""索引并按可见版本交付与测试原消息关联的分派回执。"""

import hashlib
import sqlite3

from dmsa.memory.adapters.dispatch import PREFIX, Dispatch, parse_dispatch
from dmsa.memory.adapters.invariant import PREFIX as INVARIANT_PREFIX
from dmsa.memory.adapters.invariant import InvariantBaseline, parse_baseline
from dmsa.memory.adapters.invariant_examples import PREFIX as EXAMPLES_PREFIX
from dmsa.memory.adapters.invariant_examples import detail_kind, parse_examples
from dmsa.memory.coding.temporal import AsOf, as_of_filter


def index_dispatch(db: sqlite3.Connection, scope: str, chunk: str, text: str, session: str) -> None:
    """同一提交会话中的完整工具消息按原测试消息和节点建立反向索引。"""
    event: InvariantBaseline | Dispatch
    if text.startswith(EXAMPLES_PREFIX):
        examples = parse_examples(text)
        if examples is None:
            return
        event = examples.record
        kind = detail_kind(event) + ":"
        encoded = examples.encode()
    else:
        invariant = text.startswith(INVARIANT_PREFIX)
        kind = "invariant_for:" if invariant else "dispatch_for:"
        parsed = parse_baseline(text) if invariant else parse_dispatch(text)
        if not parsed:
            return
        event = parsed
        encoded = event.encode()
    if event.revision == session:
        version = hashlib.sha256(encoded.encode("utf8")).hexdigest()
        db.execute(
            "INSERT INTO code_relations VALUES(?,?,?,?)",
            (scope, chunk, kind + version, event.source + " " + event.node),
        )


def _linked(
    db: sqlite3.Connection, scope: str, source: str, node: str, as_of: AsOf | None, kind: str
) -> tuple[str, str] | None:
    """只接受同源同版本唯一的一种可见观测。"""
    clause, params = as_of_filter("c", as_of)
    rows = db.execute(
        "SELECT MIN(c.id),c.text FROM code_relations r JOIN chunks c "
        "ON c.id=r.chunk_id AND c.user_id=r.user_id JOIN messages m "
        "ON m.id=? AND m.user_id=c.user_id AND m.session_id=c.session_id AND m.role='tool' "
        "JOIN memory_stats s ON s.chunk_id=c.id AND s.user_id=c.user_id "
        "WHERE r.user_id=? AND r.rel_type GLOB ? AND r.target=? AND s.evicted=0 "
        + clause
        + " GROUP BY r.rel_type ORDER BY MIN(c.id) LIMIT 2",
        (source, scope, kind + ":*", source + " " + node, *params),
    ).fetchall()
    return (str(rows[0][0]), str(rows[0][1])) if len(rows) == 1 else None


def invariant_note(
    db: sqlite3.Connection, scope: str, source: str, node: str, as_of: AsOf | None
) -> str:
    """交付父版通过数和可复测指纹。候选补丁的结果由持有源码的调用方另测。"""
    row = _linked(db, scope, source, node, as_of, "invariant_for")
    event = parse_baseline(row[1]) if row else None
    if not row or not event:
        return ""
    examples = (f"parent_failed_check={event.failing}\n" if event.failing else "") + (
        f"parent_passed_control={event.control}\n" if event.control else ""
    )
    detail = _linked(db, scope, source, node, as_of, detail_kind(event))
    observed = parse_examples(detail[1]) if detail else None
    if detail and observed and observed.record == event:
        examples += "\n".join(observed.lines()) + f"\nparent_examples_source=@{detail[0]}\n"
    return examples + (
        f"historical_invariants={event.passed}/{event.total} recipe={event.recipe} "
        f"baseline={event.baseline} rev={event.revision} @{row[0]}\n"
    )


def invariant_origin(
    db: sqlite3.Connection,
    scope: str,
    hits: tuple[str, ...],
    as_of: AsOf | None,
    families: tuple[str, ...] = ("ordered.doc", "ordered.assert"),
) -> str | None:
    """回执自己命中关键词时，沿有效链接找回同版本原测试，避免回执挤走证据。"""
    if not hits or not families:
        return None
    visible, params = as_of_filter("c", as_of)
    receipt_visible, receipt_params = as_of_filter("receipt", as_of)
    marks = ",".join("?" for _ in hits)
    family_marks = ",".join("?" for _ in families)
    rows = db.execute(
        "SELECT DISTINCT c.id FROM code_relations r JOIN chunks receipt "
        "ON receipt.user_id=r.user_id AND receipt.id=r.chunk_id "
        "JOIN test_contracts t ON t.user_id=r.user_id AND t.mid=substr(r.target,1,64) "
        "AND t.node=substr(r.target,66) JOIN chunks c ON c.user_id=t.user_id AND c.id=t.cid "
        "AND c.session_id=receipt.session_id JOIN memory_stats sc ON sc.chunk_id=c.id "
        "AND sc.user_id=c.user_id JOIN memory_stats sr ON sr.chunk_id=receipt.id "
        "AND sr.user_id=receipt.user_id WHERE r.user_id=? AND (r.rel_type GLOB 'invariant_for:*' "
        "OR r.rel_type GLOB 'invariant_detail:*') "
        f"AND r.chunk_id IN ({marks}) AND sc.evicted=0 AND sr.evicted=0 AND c.role='tool' "
        f"AND t.family IN ({family_marks})" + visible + receipt_visible + " LIMIT 2",
        (scope, *hits, *families, *params, *receipt_params),
    ).fetchall()
    return str(rows[0][0]) if len(rows) == 1 else None


def dispatch_note(
    db: sqlite3.Connection, scope: str, source: str, node: str, as_of: AsOf | None
) -> str:
    """按原始测试消息、节点和提交取可见回执；遇到冲突保留原测试说明。"""
    row = _linked(db, scope, source, node, as_of, "dispatch_for")
    if not row:
        return ""
    event = parse_dispatch(row[1])
    if not event:
        return ""
    lines = [f"historical_dispatch={event.caller}:{event.line} @{row[0]} rev={event.revision}"]
    for t in event.targets:
        lines.append(
            f"observed_target={t.path}::{t.symbol} line={t.line} [{t.parameter}] {t.quote}"
        )
    for hop in event.helpers:
        t = hop.target
        lines.append(
            f"observed_helper={t.path}::{t.symbol} line={t.line} "
            f"via={hop.caller}:{hop.call_line} [{t.parameter}] {t.quote}"
        )
    return "\n".join(lines) + "\n"


def backfill_dispatch(db: sqlite3.Connection) -> None:
    """为已保存的完整工具观测一次性补建索引。"""
    with db:
        db.execute("BEGIN IMMEDIATE")
        for key, prefix in (
            ("test_dispatch_v1", PREFIX),
            ("test_invariant_v1", INVARIANT_PREFIX),
            ("test_invariant_examples_v1", EXAMPLES_PREFIX),
        ):
            if db.execute("SELECT 1 FROM metadata WHERE key=?", (key,)).fetchone():
                continue
            for row in db.execute(
                "SELECT c.user_id,c.id,c.text,c.session_id FROM chunks c JOIN messages m "
                "ON m.id=c.message_id AND m.user_id=c.user_id WHERE c.role='tool' AND c.start=0 "
                "AND c.text LIKE ? AND c.text=m.content",
                (prefix + "%",),
            ):
                index_dispatch(db, *row)
            db.execute("INSERT INTO metadata VALUES(?,'1')", (key,))
