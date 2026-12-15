"""原文里的显式因果引用 → 依赖组, 以及主体状态行的索引 (确定性规则, 不需要模型).

只有用户消息里**独占一行**的因果引用才算数, 且被引用的前提与得出结论的那一行都必须
能在原文里逐字找到:

    Carol lives in Paris.
    This is because Alice lives in Paris.

    I can book business class for this trip.
    This is because the employee policy allows business class for senior employees
    and I am travelling to Berlin next week.

结论行是同一条消息里唯一不是引用的行 (事实行按事实编址, 其余按原文行编址); 引用行按
「and / 且」拆成子句, 每个子句都要能在本作用域、引用写入时已经知道的消息里找到同义
断言 (事实按键匹配) 或逐字相同的原文行。任何一环对不上就整条放弃, 不做部分登记 ——
程序无法证明的依赖不进入正式图。两段文字只是相似不算引用。

登记结果与扫描时机无关: 组号由 (作用域, 结论, 前提, 引用消息的写入版本) 决定, 重复
扫描得到同一批组; 边从引用消息的写入版本起可见, 所以事后才物化的依赖不会倒流进更早
的历史回看。同一趟扫描顺带把「某主体已被取消 / 恢复」的状态行、条款行登记进索引
(:mod:`support_rules`), 把单值属性的陈述行登记进 :mod:`support_properties`, 同样按写入版本。
"""

from __future__ import annotations

import itertools
import re
import sqlite3
from dataclasses import replace

from dmsa.memory.adapters.text import FACT, RELATIONS
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT, register_group
from dmsa.memory.kernel.support_nodes import Node, require_scope
from dmsa.memory.kernel.support_progress_store import (
    Progress,
    read_progress,
    write_progress,
)
from dmsa.memory.kernel.support_properties import index_properties
from dmsa.memory.kernel.support_rules import index_provisions, index_status
from dmsa.memory.kernel.support_store import ensure_support_tables, scope_revision

CITATION_EN = re.compile(r"^(?:this is because|because)\s+(.+)$", re.I)
CITATION_ZH = re.compile(r"^(?:这是因为|因为|依据[:：]?)\s*(.+)$")
CLAUSE_SPLIT = re.compile(r"\s+and\s+|，且|,且|且|以及|并且", re.I)
# 一条引用最多展开多少个组: 每个子句的同义断言做笛卡尔积, 超出上限说明库里
# 同一断言的复述过多, 无法可靠指认, 整条放弃。
MAX_GROUPS = 16
NOT_SCANNED = -1
# 逐字匹配前先用这么长的前缀做 SQL 预筛; 短于它的子句整句预筛。
_PREFIX = 40


def _stored_values(value: str) -> tuple[str, ...]:
    """返回子句的值在事实表里可能的形态: 原值, 以及方向 01 剥离范围词后的裸值."""
    try:
        from dmsa.memory.adapters.claim_scope import refine_fact_value
    except ImportError:  # 01 未交付的副本里事实表存的就是原值。
        return (value,)
    return (value, refine_fact_value(value)[0])


def _clause_fact(clause: str) -> tuple[str, str, str] | None:
    """把一个子句解析成 (主体, 关系, 值); 不是事实索引认识的单句时返回 None."""
    match = FACT.fullmatch(clause.strip())
    if not match:
        return None
    who, verb, value = (match[name].strip().casefold() for name in ("who", "verb", "value"))
    if not value or len(value) > 100:
        return None
    relation = next(
        (key for key, pattern in RELATIONS.items() if re.fullmatch(pattern, verb, re.I)), ""
    )
    return (who, relation, value) if relation else None


def citation_clauses(line: str) -> tuple[str, ...]:
    """返回一行因果引用里的前提子句; 不是引用行时返回空元组."""
    text = line.strip()
    match = CITATION_EN.match(text) or CITATION_ZH.match(text)
    if not match:
        return ()
    body = match[1].strip().rstrip("。.")
    if not body:
        return ()
    return tuple(part.strip() for part in CLAUSE_SPLIT.split(body) if part.strip())


def _fold(text: str) -> str:
    """逐字比较用的归一化: 忽略大小写、空白差异与句末标点."""
    return " ".join(text.casefold().split()).rstrip(".。!！")


def _matching_facts(
    db: sqlite3.Connection,
    scope: str,
    conclusion: Node,
    parsed: tuple[str, str, str],
    revision: int,
) -> list[Node]:
    """找出引用写入时已知的、与子句同义的事实断言 (结论自身除外), 按版本与消息排序."""
    who, relation, value = parsed
    accepted = _stored_values(value)
    rows = db.execute(
        "SELECT mid,body,value FROM temporal_facts WHERE user_id=? AND subject=? "
        "AND relation=? AND revision<=? ORDER BY revision,mid,body",
        (scope, who, relation, revision),
    ).fetchall()
    return [
        Node.fact(scope, str(row["mid"]), str(row["body"]))
        for row in rows
        if str(row["value"]) in accepted
        and (str(row["mid"]), str(row["body"])) != (conclusion.key, conclusion.body)
    ]


def _matching_lines(
    db: sqlite3.Connection, scope: str, conclusion: Node, clause: str, revision: int
) -> list[Node]:
    """找出引用写入时已知的、与子句逐字相同的原文行 (结论自身除外)."""
    needle = clause.strip()[:_PREFIX]
    for mark in ("\\", "%", "_"):
        needle = needle.replace(mark, f"\\{mark}")
    rows = db.execute(
        "SELECT m.id,m.content FROM messages m "
        "JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id "
        "WHERE m.user_id=? AND m.role='user' AND r.revision<=? AND m.id<>? "
        r"AND m.content LIKE ? ESCAPE '\' ORDER BY r.revision,m.ordinal,m.id",
        (scope, revision, conclusion.key, f"%{needle}%"),
    ).fetchall()
    wanted = _fold(clause)
    found: list[Node] = []
    for row in rows:
        for line in str(row["content"]).splitlines():
            text = line.strip()
            if text and _fold(text) == wanted:
                found.append(Node.line(scope, str(row["id"]), text))
    return found


def _premises(
    db: sqlite3.Connection, scope: str, conclusion: Node, clause: str, revision: int
) -> list[Node]:
    """一个子句对应的前提节点: 先按事实键找, 找不到再按原文行逐字找."""
    parsed = _clause_fact(clause)
    if parsed is not None:
        found = _matching_facts(db, scope, conclusion, parsed, revision)
        if found:
            return found
    return _matching_lines(db, scope, conclusion, clause, revision)


def _conclusion(db: sqlite3.Connection, scope: str, mid: str, text: str) -> Node:
    """结论行按事实编址 (若它是本消息的事实), 否则按原文行编址."""
    row = db.execute(
        "SELECT 1 FROM temporal_facts WHERE user_id=? AND mid=? AND body=? AND relation<>'alias'",
        (scope, mid, text),
    ).fetchone()
    return Node.fact(scope, mid, text) if row else Node.line(scope, mid, text)


def _width(alternatives: list[list[Node]]) -> int:
    """返回各子句前提笛卡尔积的规模."""
    total = 1
    for items in alternatives:
        total *= len(items)
    return total


def _index_message(
    db: sqlite3.Connection, scope: str, mid: str, content: str, revision: int
) -> int:
    """为一条用户消息里的因果引用登记依赖组, 返回新增组数."""
    offset, cited, asserted = 0, [], []
    for line in content.splitlines(keepends=True):
        start, offset = offset, offset + len(line)
        text = line.strip()
        if not text:
            continue
        clauses = citation_clauses(text)
        if clauses:
            cited.append((clauses, start, offset))
        else:
            asserted.append(text)
    if not cited or len(asserted) != 1:
        return 0
    conclusion = _conclusion(db, scope, mid, asserted[0])
    added = 0
    for clauses, start, end in cited:
        alternatives: list[list[Node]] = []
        for clause in clauses:
            found = _premises(db, scope, conclusion, clause, revision)
            if not found:
                alternatives = []
                break
            alternatives.append(found)
        if not alternatives or _width(alternatives) > MAX_GROUPS:
            continue
        for combination in itertools.product(*alternatives):
            register_group(
                db,
                scope,
                conclusion,
                list(combination),
                origin=ORIGIN_EXPLICIT,
                evidence=[f"{mid}:{start}:{end}"],
                known_rev=revision,
            )
            added += 1
    return added


def index_citations(db: sqlite3.Connection, scope: str) -> int:
    """把 scope 内新写入的显式因果引用物化为依赖组, 返回新增组数 (幂等).

    只扫描写入版本高于已扫描水位的使用者消息; 扫描、登记与水位更新在同一事务内
    完成, 中断后重跑得到同一批组。调用方已开启事务时加入该事务。
    """
    require_scope(scope)
    ensure_support_tables(db)
    outer = db.in_transaction
    if not outer:
        db.execute("BEGIN IMMEDIATE")
    added = 0
    try:
        current = scope_revision(db, scope)
        progress = read_progress(db, scope)
        scanned = progress.scanned_rev if progress else NOT_SCANNED
        if scanned < current:
            rows = db.execute(
                "SELECT m.id,m.content,r.revision FROM messages m "
                "JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id "
                "WHERE m.user_id=? AND m.role='user' AND r.revision>? AND r.revision<=? "
                "ORDER BY r.revision,m.ordinal",
                (scope, scanned, current),
            ).fetchall()
            for row in rows:
                mid, content, revision = str(row["id"]), str(row["content"]), int(row["revision"])
                added += _index_message(db, scope, mid, content, revision)
                index_status(db, scope, mid, content, revision)
                index_provisions(db, scope, mid, content, revision)
                index_properties(db, scope, mid, content, revision)
            watermarks = (
                replace(progress, scanned_rev=current)
                if progress
                else Progress(current, NOT_SCANNED, "")
            )
            write_progress(db, scope, watermarks)
    except BaseException:
        if not outer:
            db.rollback()
        raise
    if not outer:
        db.commit()
    return added


__all__ = ["CITATION_EN", "CITATION_ZH", "MAX_GROUPS", "citation_clauses", "index_citations"]
