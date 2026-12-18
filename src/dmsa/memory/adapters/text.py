"""有来源的状态更新与两跳查证；只提取明确陈述的关系。"""

from __future__ import annotations

import re
import sqlite3
from datetime import date

from dmsa.memory.adapters.claim_scope import refine_fact_value
from dmsa.memory.adapters.fact_supersede import active_filter, reconcile_on_insert
from dmsa.memory.coding.models import CodingMemoryValidationError, SearchHit, SourceMessage
from dmsa.memory.kernel.scope_guards import guard_to_json

NAME = r"(?:[A-Z][a-zA-Z'-]{0,39}|I|我|[\u4e00-\u9fff]{2,8})"
RELATIONS = {
    "home": r"(?:lives? in|moved to|住在|搬到)",
    "manager": r"(?:reports? to|汇报给)",
    "preference": r"(?:prefers?|更喜欢|喜欢)",
}
FACT = re.compile(
    rf"^(?:as of \d{{4}}-\d{{2}}-\d{{2}},?\s*)?(?P<who>{NAME})\s*"
    rf"(?P<verb>{'|'.join(RELATIONS.values())})\s*"
    r"(?P<value>[^.!?。！？,，\n]+?)(?:\s+(?:from|since)\s+(?P<start>\d{4}-\d\d-\d\d))?"
    r"(?:\s+until\s+(?P<end>\d{4}-\d\d-\d\d))?[.。]?$",
    re.I,
)
DATE = re.compile(r"\d{4}-\d\d-\d\d")
ALIAS = re.compile(rf"^(?P<who>{NAME}) is also known as (?P<alias>{NAME})[.]?$")
TEMPORARY = re.compile(
    r"\b(?:maybe|temporarily|today|this (?:week|month)|might|sometimes)\b|可能|暂时|这周|今天", re.I
)


def valid_date(value: str) -> str:
    """校验 ISO 日历日期。"""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise CodingMemoryValidationError("invalid fact date") from exc


def index_fact(
    db: sqlite3.Connection, scope: str, mid: str, revision: int, msg: SourceMessage
) -> None:
    """记录事实有效区间与首次可见版本；未知的临时事实保留为原文。"""
    if msg.role != "user":
        return
    for line in msg.content.splitlines():
        normalized = line.strip()
        alias = ALIAS.fullmatch(normalized)
        if alias and alias["who"].casefold() != alias["alias"].casefold():
            db.execute(
                "INSERT OR IGNORE INTO temporal_facts"
                "(user_id, mid, subject, relation, value, valid_from, valid_until, "
                "revision, body, guard) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    mid,
                    alias["alias"].casefold(),
                    "alias",
                    alias["who"].casefold(),
                    "",
                    "",
                    revision,
                    normalized,
                    "",
                ),
            )
            reconcile_on_insert(
                db,
                scope,
                mid=mid,
                body=normalized,
                revision=revision,
                subject=alias["alias"].casefold(),
                relation="alias",
                value=alias["who"].casefold(),
                valid_from="",
            )
            continue
        if re.search(r"\btemporarily\b", normalized, re.I):
            if not re.search(r"\bfrom \d{4}-\d\d-\d\d until \d{4}-\d\d-\d\d", normalized):
                continue
            normalized = re.sub(r"\btemporarily\s+", "", normalized, count=1, flags=re.I)
        match = FACT.fullmatch(normalized)
        if not match or TEMPORARY.search(normalized):
            continue
        who, verb, value = (match[k].strip().casefold() for k in ("who", "verb", "value"))
        if not value or len(value) > 100:
            continue
        key = next(k for k, v in RELATIONS.items() if re.fullmatch(v, verb, re.I))
        prefix = DATE.match(line.strip()[6:]) if line.lower().strip().startswith("as of ") else None
        start = match["start"] or (prefix[0] if prefix else "")
        end = match["end"] or ""
        try:
            if start:
                valid_date(start)
            if end:
                valid_date(end)
        except CodingMemoryValidationError:
            continue
        if end and start >= end:
            continue
        # 从值文本里剥出范围词 (工作日/周末/月份等), 让并存条件不再互相覆盖.
        bare_value, fact_guard = refine_fact_value(value)
        if not bare_value:
            bare_value, fact_guard = value, ()
        db.execute(
            "INSERT OR IGNORE INTO temporal_facts"
            "(user_id, mid, subject, relation, value, valid_from, valid_until, "
            "revision, body, guard) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                scope, mid, who, key, bare_value, start, end,
                revision, line.strip(), guard_to_json(fact_guard),
            ),
        )
        if not end:
            reconcile_on_insert(
                db,
                scope,
                mid=mid,
                body=line.strip(),
                revision=revision,
                subject=who,
                relation=key,
                value=bare_value,
                valid_from=start,
                guard=guard_to_json(fact_guard),
            )


def _mentions(query: str, names: set[str]) -> set[str]:
    """中文按每处出现的最长已知姓名消歧，保留另一次独立提及的短名。"""
    chinese = {name for name in names if re.fullmatch(r"[一-鿿]+", name)}
    if not chinese:
        return names
    found = names - chinese
    pattern = "|".join(map(re.escape, sorted(chinese, key=lambda n: (-len(n), n))))
    for match in re.finditer(pattern, query):
        # 短名后仍紧接姓名字符时，不能把陌生长名当成本人。
        tail = query[match.end():]
        if re.match(
            r"^(?!和|与|及|或|跟|现在|目前|最近|到底|分别|还|家|的|都)[一-鿿]{1,6}住[在哪]", tail
        ):
            continue
        found.add(match[0])
    return found


def fact_hits(
    db: sqlite3.Connection, scope: str, query: str, k: int, day: str, revision: int | None
) -> list[SearchHit] | None:
    """明确主语和关系后按已知版本和有效期查证；并列矛盾保留出处。"""
    q = query[:4096].casefold()
    home = bool(re.search(r"\b(where|live|lives)\b|住哪|住在", q))
    preference = bool(re.search(r"\b(prefer|prefers|preference)\b|喜欢", q))
    manager = bool(re.search(r"\b(manager|reports? to)\b|上司|汇报给", q))
    if not (home or preference or manager):
        return None
    relation = "manager" if manager else "preference" if preference else "home"
    words = set(re.findall(r"[a-z][a-z'-]*", q))
    words.update(m[0] for m in re.finditer(r"[\u4e00-\u9fff]+", q))
    names = {w for w in words if w}
    if "my" in words or "我" in q:
        names.update(("i", "我"))
    for run in re.findall(r"[\u4e00-\u9fff]+", q):
        for i in range(len(run)):
            names.update(run[i : i + n] for n in range(2, min(8, len(run) - i) + 1))
            if len(names) >= 512:
                break
        if len(names) >= 512:
            break
    if not names:
        return None

    def lookup(subject: str, key: str) -> list[tuple[str, str, str]]:
        clause, params = active_filter("t", revision)
        rows = db.execute(
            "SELECT t.mid,t.value,t.body,t.valid_from,t.revision FROM temporal_facts t "
            "WHERE t.user_id=? AND t.subject=? AND t.relation=? AND t.revision<=? "
            "AND t.valid_from<=? AND (t.valid_until='' OR t.valid_until>?)"
            + clause
            + " ORDER BY t.valid_from DESC,t.revision DESC,t.mid LIMIT 8",
            (
                scope,
                subject,
                key,
                revision if revision is not None else 2**63 - 1,
                day,
                day,
                *params,
            ),
        ).fetchall()
        return [(r[0], r[1], r[2]) for r in rows if (r[3], r[4]) == (rows[0][3], rows[0][4])]

    names = {w[:-2] if w.endswith("'s") else w for w in names}
    hits: list[SearchHit] = []
    candidates = sorted(names)[:768]
    slots = ",".join("?" for _ in candidates)
    clause, params = active_filter("t", revision)
    subjects = db.execute(
        f"SELECT DISTINCT t.subject FROM temporal_facts t WHERE t.user_id=? "
        f"AND t.subject IN ({slots}) "
        "AND t.relation=? AND t.revision<=?"
        + clause
        + " ORDER BY t.subject",
        (
            scope,
            *candidates,
            relation,
            revision if revision is not None else 2**63 - 1,
            *params,
        ),
    ).fetchall()
    aliases = db.execute(
        f"SELECT t.subject,t.value,t.mid,t.body FROM temporal_facts t WHERE t.user_id=? "
        f"AND t.subject IN ({slots}) AND t.relation='alias' AND t.revision<=?"
        + clause
        + " ORDER BY t.subject",
        (
            scope,
            *candidates,
            revision if revision is not None else 2**63 - 1,
            *params,
        ),
    ).fetchall()
    aliases_by_name: dict[str, list[tuple[str, str, str]]] = {}
    for alias, target, mid, body in aliases:
        aliases_by_name.setdefault(alias, []).append((target, mid, body))
    recognized = bool(subjects or aliases)
    mentioned = _mentions(q, {row[0] for row in subjects} | set(aliases_by_name))
    subjects = [row for row in subjects if row[0] in mentioned]
    direct = {row[0] for row in subjects}
    for alias, records in aliases_by_name.items():
        if alias not in mentioned or alias in direct or len({row[0] for row in records}) != 1:
            continue
        target, mid, body = records[0]
        for fact_mid, _, fact_body in lookup(target, relation):
            hits.append(
                SearchHit(fact_mid, f"[source={mid}] {body}\n[source={fact_mid}] {fact_body}", 1.0)
            )
    for (name,) in subjects:
        for mid, value, body in lookup(name, relation):
            if home and manager:
                for other, _, second in lookup(value, "home"):
                    hits.append(
                        SearchHit(other, f"[source={mid}] {body}\n[source={other}] {second}", 1.0)
                    )
            else:
                hits.append(SearchHit(mid, f"[source={mid}] {body}", 1.0))
    return hits[:k] if recognized else None
