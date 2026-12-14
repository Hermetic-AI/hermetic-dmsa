"""在有来源的工具或用户观测中寻找单一条件变化对应的相反结果。"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.kernel.observation_lifecycle import (
    cond_key,
    record_observation,
    revoked_keys,
)

if TYPE_CHECKING:
    from dmsa.memory.coding.storage import CodingStore

PAIR = re.compile(r"\b([\w.-]+)=([^\s,;]+)")
ASSERT = re.compile(
    r"""^\s*(?:E\s+)?assert\s+([\w.]+)\(\s*(\w+)\s*=\s*['"]?([\w.-]+)['"]?\s*\)\s*==\s*([\w.-]+)\s*[#;,]\s*actual=([\w.-]+)\s*$"""
)
SPOKEN = re.compile(
    r"(?P<condition>单租户|跨租户|single[- ]tenant|cross[- ]tenant)\s*"
    r"(?:读取|读|返回|reads?\s+|returns?\s+)?\s*(?P<bad>错(?:误)?的?)?"
    r"(?P<metric>价格|余额|price|balance)\s*"
    r"(?P<state>正常|正确|错误|不符|(?:is\s+)?(?:correct|wrong|incorrect))?",
    re.I,
)
HYPOTHETICAL = re.compile(
    r"如果|猜测|应该|可能|假设|是否|[?？]|\b(?:if|maybe|expect to|should|might|would)\b", re.I
)
DENIED = re.compile(
    r"未|没有|并非|并无|不存在|不曾|不成立|不是|否认|不再|没(?:出现|复现|发生)|"
    r"\b(?:not|never|no)\b|n['’]t\b",
    re.I,
)
WITHDRAWN = re.compile(r"撤回|收回|误报|更正.{0,8}(报告|记录)|\b(?:retract\w*|false alarm)\b", re.I)


@dataclass(frozen=True)
class Observation:
    """一个可比较的对象、条件集合及实际观察到的状态。"""

    metric: str
    conditions: tuple[tuple[str, str], ...]
    passed: bool
    quote: str
    expected: str | None = None
    actual: str | None = None


def changes_observations(text: str) -> bool:
    """相同句子在另一会话或撤回之后重新出现时仍有新含义。"""
    return any(
        WITHDRAWN.search(line)
        or (SPOKEN.search(line) and DENIED.search(line))
        or parse_observations(line)
        for line in text.splitlines()
    )


def index_message(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    role: str,
    text: str,
    revision: int,
) -> None:
    """只索引含条件观测或撤回的来源消息，正文仍在 messages 中。"""
    if role in ("tool", "user") and changes_observations(text):
        db.execute("INSERT OR IGNORE INTO observation_sources VALUES(?,?,?)", (scope, session, mid))
        for line in text.splitlines():
            for observation in parse_observations(line):
                record_observation(db, scope, session, mid, revision, observation)


def backfill_observations(db: sqlite3.Connection) -> None:
    """单事务补建旧库来源标记，重启时复用。"""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM metadata WHERE key='observation_sources_v1'").fetchone():
            return
        for row in db.execute(
            "SELECT m.user_id,m.session_id,m.id,m.role,m.content,r.revision "
            "FROM messages m JOIN requests r ON r.user_id=m.user_id "
            "AND r.request_id=m.request_id WHERE m.role IN ('tool','user')"
        ):
            index_message(db, *row)
        db.execute("INSERT INTO metadata VALUES('observation_sources_v1','1')")


def parse_observations(line: str) -> list[Observation]:
    """省略实测值的断言、栈帧、预测和匿名好坏评价没有判别资格。"""
    line = line.strip()
    if (
        len(line) > 480
        or HYPOTHETICAL.search(line)
        or DENIED.search(line)
        or WITHDRAWN.search(line)
    ):
        return []
    assertion = ASSERT.fullmatch(line)
    if assertion:
        metric, key, value, expected, actual = assertion.groups()
        return [Observation(metric, ((key, value),), expected == actual, line, expected, actual)]
    found = PAIR.findall(line)
    tokens = dict(found)
    if len(tokens) != len(found):
        return []
    if {"metric", "actual", "expected"} <= tokens.keys() and not PAIR.sub("", line).strip(" ,;\t"):
        metric = tokens.pop("metric")
        actual, expected = tokens.pop("actual"), tokens.pop("expected")
        conditions = tuple(sorted(tokens.items()))
        if conditions:
            return [Observation(metric, conditions, actual == expected, line, expected, actual)]
    result = []
    for clause in re.split(r"[，,。；;！!]", line):
        clause = clause.strip().rstrip(".")
        match = SPOKEN.fullmatch(re.sub(r"^(?:实测|观察到|已确认|出现了?)[:： ]*", "", clause))
        if not match:
            continue
        state = match["state"] or ""
        if not state and not match["bad"]:
            continue
        condition = match["condition"].lower()
        value = "single" if condition.startswith(("单", "single")) else "cross"
        positive = state.lower() in ("正常", "正确", "correct", "is correct")
        if match["bad"] and positive:
            continue
        metric = {"价格": "price", "余额": "balance"}.get(match["metric"], match["metric"].lower())
        result.append(Observation(metric, (("tenant", value),), positive, clause))
    # Ground Chinese parallel clauses with an omitted subject in the first half.
    ellipsis = re.fullmatch(r"(单租户|跨租户)(正常|错误)[，,]\s*(.+?)[。.]?", line.strip())
    if ellipsis and len(result) == 1 and result[0].quote == ellipsis[3]:
        value = "single" if ellipsis[1] == "单租户" else "cross"
        if result[0].conditions != (("tenant", value),):
            result.insert(
                0,
                Observation(
                    result[0].metric,
                    (("tenant", value),),
                    ellipsis[2] == "正常",
                    ellipsis[1] + ellipsis[2],
                ),
            )
    return result


def _correct(
    records: list[tuple[str, str, Observation]],
    line: str,
    latest: tuple[str, str, Observation] | None,
) -> None:
    """先判定言语行为，再只撤销同会话内能定位的原观测。"""
    act = WITHDRAWN.search(line)
    if act and (
        DENIED.search(line[: act.start()])
        or re.search(r"没(?:有)?(?:明确)?$|不(?:予|会)?$|不要$", line[: act.start()].rstrip())
    ):
        return
    ids = re.findall(r"(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])", line)
    pairs = PAIR.findall(line.strip(" 。；，！.!"))
    fields = dict(pairs)
    spoken = list(SPOKEN.finditer(line))
    if ids and act:
        if len(ids) == 1:
            records[:] = [r for r in records if ids[0] not in r[:2]]
        return
    if pairs:
        if not act or len(fields) != len(pairs) or not {"metric", "expected"} <= fields.keys():
            return
        metric, expected = fields.pop("metric"), fields.pop("expected")
        actual = fields.pop("actual", None)
        if not fields:
            return
        matches = [
            i
            for i, (_, _, obs) in enumerate(records)
            if (obs.metric, obs.expected, dict(obs.conditions)) == (metric, expected, fields)
            and (actual is None or actual == obs.actual)
        ]
    elif len(spoken) == 1:
        m = spoken[0]
        metric = {"价格": "price", "余额": "balance"}.get(m["metric"], m["metric"].lower())
        condition = "single" if m["condition"].lower().startswith(("单", "single")) else "cross"
        state = (m["state"] or "").lower()
        failed = bool(
            m["bad"] or state in ("错误", "不符", "wrong", "incorrect", "is wrong", "is incorrect")
        )
        positive = state in ("正常", "正确", "correct", "is correct")
        if not act and not (failed or positive):
            return
        matches = [
            i
            for i, (_, _, obs) in enumerate(records)
            if obs.metric == metric
            and dict(obs.conditions) == {"tenant": condition}
            and ((not failed and not positive) or obs.passed == positive)
        ]
    elif act and re.fullmatch(
        r"(?:请)?(?:撤回|收回)(?:刚才的)?上一条(?:故障|观测|测试)?(?:报告|记录|观测)?[。.!！ ]*"
        r"|(?:please )?retract (?:the )?(?:previous|last) (?:report|observation)[.! ]*",
        line.strip(),
        re.I,
    ):
        matches = [i for i, record in enumerate(records) if record == latest]
    else:
        return
    if not act or len(matches) == 1:
        for i in reversed(matches):
            records.pop(i)


def condition_notes(
    store: CodingStore, scope: str, ranks: dict[str, float], as_of: AsOf | None, weight: float
) -> dict[str, str]:
    """在同会话中配对。保持其它条件相等，冲突或多因素变化时放弃。"""
    seeds = set(sorted(ranks, key=lambda cid: (-ranks[cid], cid))[:24])
    sessions = sorted(
        {
            str(r["session_id"])
            for r in store.rows_by_ids(scope, tuple(seeds), as_of)
            if r["role"] in ("tool", "user")
        }
    )
    if not sessions:
        return {}
    clause, params = as_of_filter("c", as_of)
    slots = ",".join("?" for _ in sessions)
    rows = store.db.execute(
        "SELECT c.id,c.session_id,c.text,c.start,substr(m.content,c.start,1),"
        "substr(m.content,c.end+1,1),m.id FROM observation_sources o "
        "JOIN messages m ON m.id=o.mid JOIN chunks c ON c.user_id=o.user_id AND c.message_id=m.id "
        "JOIN requests r ON r.user_id=c.user_id AND r.request_id=c.request_id "
        f"WHERE o.user_id=? AND o.session_id IN ({slots}) "
        "AND NOT EXISTS (SELECT 1 FROM memory_stats s WHERE s.chunk_id=c.id AND s.evicted=1) "
        + clause
        + " ORDER BY c.session_id,r.revision,m.ordinal,c.start",
        (scope, *sessions, *params),
    )
    active: dict[str, list[tuple[str, str, Observation]]] = defaultdict(list)
    latest: dict[str, tuple[str, str, Observation]] = {}
    revoked = revoked_keys(store.db, scope, sessions, as_of)
    for cid, session, body, start, prev, following, mid in rows:
        lines = body.splitlines()
        if start and prev not in ("\n", "\r"):
            lines = lines[1:]
        if following not in ("", "\r", "\n") and not body.endswith(("\n", "\r")):
            lines = lines[:-1]
        for line in lines:
            if HYPOTHETICAL.search(line):
                continue
            if WITHDRAWN.search(line) or DENIED.search(line):
                _correct(active[session], line, latest.get(session))
            else:
                for obs in parse_observations(line):
                    latest[session] = (cid, mid, obs)
                    if (mid, obs.quote, obs.metric, cond_key(obs.conditions)) not in revoked:
                        active[session].append(latest[session])
    groups: dict[tuple[str, str, str | None], list[tuple[str, Observation]]] = defaultdict(list)
    for session, records in active.items():
        for cid, _, obs in records:
            if cid in seeds:
                groups[(session, obs.metric, obs.expected)].append((cid, obs))
    notes: dict[str, str] = {}
    best = max(ranks.values(), default=0.0)
    for members in groups.values():
        states: dict[tuple[tuple[str, str], ...], set[bool]] = defaultdict(set)
        for _, obs in members:
            states[obs.conditions].add(obs.passed)
        for cid, obs in members:
            left = dict(obs.conditions)
            if len(states[obs.conditions]) != 1:
                continue
            for rival, other in members:
                right = dict(other.conditions)
                if (
                    obs.passed == other.passed
                    or len(states[other.conditions]) != 1
                    or left.keys() != right.keys()
                    or sum(left[k] != right[k] for k in left) != 1
                ):
                    continue
                notes[cid] = f"[observed {cid}: {obs.quote} | {rival}: {other.quote}]\n"
                ranks[cid] = max(ranks[cid], best + 0.01 * weight)
                break
    return notes
