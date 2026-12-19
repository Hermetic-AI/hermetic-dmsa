"""CodingMemory 的可选领域条件视图，不修改正式覆盖链。"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING
from uuid import uuid4

from dmsa.memory.coding.adaptive_registry import Registry, Row
from dmsa.memory.coding.adaptive_values import PROMPT, matches, normalize, parse
from dmsa.memory.coding.ids import scope_key
from dmsa.memory.coding.models import (
    CodingMemoryValidationError as Invalid,
)
from dmsa.memory.coding.models import (
    Embedder,
    require_identifier,
    require_optional_identifier,
)
from dmsa.memory.coding.search_flow import operation

if TYPE_CHECKING:
    from dmsa.memory.coding.engine import CodingMemory


class AdaptiveSchema:
    """显式提名、审核和查询。版本号独立于原始消息的版本。"""

    def __init__(self, memory: CodingMemory, user_id: str, domain: str, repo: str = "") -> None:
        """绑定已有记忆库和用户、仓库、领域分区。"""
        require_identifier(user_id, "user_id")
        require_optional_identifier(repo, "repo")
        require_identifier(domain, "domain")
        self._key = (scope_key(user_id, repo), domain)
        self._store = memory.store
        self._db = memory.store.db
        with operation(self._store), self._db:
            self._db.execute("""CREATE TABLE IF NOT EXISTS adaptive_events(
                version INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL, domain TEXT NOT NULL, payload TEXT NOT NULL)""")
            self._db.execute("""CREATE INDEX IF NOT EXISTS adaptive_scope
                ON adaptive_events(user_id,domain,version)""")

    def history(self, as_of: int | None = None) -> list[Row]:
        """按发布顺序读取本领域提名、审核依据和反例。"""
        if as_of is not None and (type(as_of) is not int or as_of < 0):
            raise Invalid("invalid schema version")
        with operation(self._store):
            return [
                dict(json.loads(payload), version=v)
                for v, payload in self._db.execute(
                    """SELECT version,payload FROM adaptive_events WHERE user_id=?
                AND domain=? AND version<=? ORDER BY version""",
                    (*self._key, as_of if as_of is not None else 2**63 - 1),
                )
            ]

    def _state(self, as_of: int | None = None) -> Registry:
        state = Registry()
        for event in self.history(as_of):
            state.apply(event["version"], event)
        return state

    @contextmanager
    def _write(self) -> Iterator[Registry]:
        with operation(self._store), self._db:
            self._db.execute("BEGIN IMMEDIATE")
            yield self._state()

    def _append(self, event: Row) -> Row:
        cur = self._db.execute(
            "INSERT INTO adaptive_events(user_id,domain,payload) VALUES(?,?,?)",
            (*self._key, json.dumps(event, ensure_ascii=False)),
        )
        return dict(event, version=cur.lastrowid)

    def _source(self, request_id: str, ordinal: int) -> tuple[str, str, int]:
        with operation(self._store):
            row = self._db.execute(
                """SELECT m.id,m.content,r.revision FROM messages m
                JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id
                WHERE m.user_id=? AND m.request_id=? AND m.ordinal=? AND m.role='user'""",
                (self._key[0], request_id, ordinal),
            ).fetchone()
            if row is None:
                raise Invalid("user message not found")
            return row[0], row[1], row[2]

    def discover(
        self, request_id: str, generate: Callable[[str], str], *, ordinal: int = 0
    ) -> list[Row]:
        """仅提名指定消息，模型在锁外运行，按消息与内容去重。"""
        require_identifier(request_id, "request_id")
        source = self._source(request_id, ordinal)
        mid, body, rev = source
        prompt = PROMPT + json.dumps({"domain": self._key[1], "text": body}, ensure_ascii=False)
        proposals = parse(generate(prompt), body)
        with self._write() as state:
            if self._source(request_id, ordinal) != source:
                raise Invalid("source changed during extraction")
            known = {
                json.dumps(r["proposal"], sort_keys=True): r
                for r in state.rows.values()
                if r["message"] == mid
            }
            fresh: list[Row] = []
            result: list[Row] = []
            for p in proposals:
                key = json.dumps(p, sort_keys=True)
                if key not in known:
                    start = body.index(p["quote"])
                    row: Row = dict(
                        p,
                        proposal=p,
                        id=uuid4().hex,
                        message=mid,
                        revision=rev,
                        request=request_id,
                        start=start,
                        end=start + len(p["quote"]),
                    )
                    known[key] = row
                    fresh.append(row)
                if known[key] not in result:
                    result.append(known[key])
            if fresh:
                self._append({"action": "discover", "rows": fresh})
            return result

    def preview(self, candidate: str, *, embedder: Embedder | None = None) -> Row:
        """查看新建、复用建议和每个可选字段的冲突。"""
        return self._state().suggest(candidate, embedder)

    def catalog(self, as_of: int | None = None) -> Row:
        """按指定版本列出定义、可用别名及尚待核准的候选。"""
        state = self._state(as_of)
        definitions = {}
        for field, definition in state.fields.items():
            if field not in state.retired:
                names = {r["name"] for r in state.evidence(field)}
                definitions[field] = dict(definition, aliases=sorted(names - {definition["name"]}))
        pending = [r for c, r in state.rows.items() if c not in state.bindings]
        return {"version": state.version, "fields": definitions, "pending": pending}

    def publish(
        self,
        candidate: str,
        *,
        version: int,
        reason: str,
        target: str | None = None,
        witness: tuple[str, str] | None = None,
    ) -> Row:
        """审核一个条件。传入目标时核对别名，反例写入日志且不改变绑定。"""
        require_identifier(reason, "reason")
        with self._write() as state:
            if type(version) is not int or state.version != version:
                raise Invalid("stale schema version")
            row = state.candidate(candidate)
            event: Row = {
                "candidate": candidate,
                "reason": reason,
                "previous": state.bindings.get(candidate),
            }
            if target is None:
                if witness is not None:
                    raise Invalid("witness requires target")
                return self._append(dict(event, action="create", field=uuid4().hex))
            diff = state.compare(candidate, target)
            if witness is not None and not diff["incompatible"]:
                a, b = witness
                if normalize(row["kind"], a) != normalize(row["kind"], b):
                    diff["counterexample"] = {"values": [a, b], "basis": reason}
            if diff["incompatible"] or diff["counterexample"]:
                return self._append(
                    dict(
                        event,
                        action="blocked",
                        target=target,
                        incompatible=diff["incompatible"],
                        counterexample=diff["counterexample"],
                    )
                )
            action = "reuse" if diff["exact"] else "alias"
            return self._append(dict(event, action=action, field=target))

    def reject(self, candidate: str, *, version: int, reason: str) -> Row:
        """排除错误提名，历史版本仍可追溯。"""
        require_identifier(reason, "reason")
        with self._write() as state:
            if type(version) is not int or state.version != version:
                raise Invalid("stale schema version")
            state.candidate(candidate)
            return self._append({"action": "reject", "candidate": candidate, "reason": reason})

    def retire(self, field: str, *, version: int, reason: str) -> Row:
        """停用字段，不删除历史定义和证据。"""
        require_identifier(reason, "reason")
        with self._write() as state:
            if type(version) is not int or state.version != version:
                raise Invalid("stale schema version")
            state.active(field)
            return self._append({"action": "retire", "field": field, "reason": reason})

    def evaluate(self, candidate: str, context: dict[str, str], *, as_of: int | None = None) -> Row:
        """限定同一消息、对象和证据角色，返回全部条件的三值匹配，不推断事实结果。"""
        state = self._state(as_of)
        anchor = state.candidate(candidate)
        checks: dict[str, bool | None] = {}
        fields: set[str] = set()
        for cid, row in state.rows.items():
            if any(row[k] != anchor[k] for k in ("message", "subject", "role")):
                continue
            field = state.bindings.get(cid)
            if field is None or field in state.retired:
                checks[cid] = None
            elif row["state"] != "na":
                fields.add(field)
                checks[cid] = matches(row, context.get(field))
        # 不能将未记录的查询维度解释成明确不限。
        result: bool | None = None
        if False in checks.values():
            result = False
        elif checks and None not in checks.values() and context.keys() <= fields:
            result = True
        return {"version": state.version, "match": result, "checks": checks}

    def search(
        self,
        field: str,
        *,
        actual: str | None = None,
        subject: str | None = None,
        as_of: int | None = None,
    ) -> list[Row]:
        """以核准编号查询，按单位传入实际值。明确返回不匹配与未知。"""
        state = self._state(as_of)
        if field in state.retired:
            return []
        state.active(field)
        return [
            dict(row, field=field, match=matches(row, actual))
            for row in state.evidence(field)
            if subject is None or row["subject"] == subject
        ]
