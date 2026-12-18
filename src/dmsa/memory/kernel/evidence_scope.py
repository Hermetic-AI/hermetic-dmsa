"""同句有效期、并列金额和有明确依赖的撤销通知。"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping

from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_rules import STATUS_REVOKED, latest_status, provision

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_EXPIRY = re.compile(
    r"\b(?:expires?|expired|expiry|until|deadline|due)\b\s*(?:\bdate\s*)?(?:(?:is|in|on|by)\s+)?"
    rf"(?:(?:19|20)\d{{2}}(?!\w|\s*(?:元|usd|yuan|dollars?))|{_MONTH}\s+"
    r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?\b)",
    re.I,
)
_STOP = frozenset(
    {
        "how",
        "the",
        "can",
        "may",
        "will",
        "for",
        "does",
        "what",
        "are",
        "this",
        "that",
        "and",
        "from",
        "with",
        "which",
        "our",
        "have",
    }
)
_AMOUNT_FIELD = re.compile(r"金额|额度|限额|上限|标准|费用|价格")


def dated_expiry(line: str) -> bool:
    """四位年份与英文月日仅在紧跟期限谓词时作为日期。"""
    return bool(_EXPIRY.search(line))


def parallel_parts(query: str) -> tuple[str, ...]:
    """仅拆分分别明确了金额问题的并列分句，不拆分单一规则的联合条件。"""
    if "分别" not in query:
        return ()
    parts = tuple(re.split(r"以及|和|与|、", query))
    if len(parts) < 2 or not all(_AMOUNT_FIELD.search(p) for p in parts):
        return ()
    return parts


def notice_row(scope: str, row: Mapping[str, object], notices: frozenset[str]) -> dict[str, object]:
    """撤销状态必须对应相同原件的完整原句，不恢复任何被筛掉的条款。"""
    item = dict(row)
    body = str(item["text"]).strip()
    if notices and len(body.splitlines()) == 1:
        item["revocation_notice"] = Node.line(scope, str(item["message_id"]), body).id in notices
    return item


def relevant_revocations(
    db: sqlite3.Connection, scope: str, day: str, known: int, query: str, texts: list[str]
) -> frozenset[str]:
    """把已授权、已过滤条款与当前撤销事件按主体相连，只保留状态节点标识。"""
    words = set(re.findall(r"[a-z]{3,}", query.casefold())) - _STOP
    if len(words) < 2:
        return frozenset()
    subjects: set[str] = set()
    for text in texts:
        for line in text.splitlines():
            if not (subject := provision(line)):
                continue
            terms = set(re.findall(r"[a-z]{3,}", line.casefold()))
            if len(words & terms) >= 2:
                subjects.add(subject)
    return frozenset(
        state.node
        for subject in subjects
        if (state := latest_status(db, scope, subject, day, known))
        and state.action == STATUS_REVOKED
    )
