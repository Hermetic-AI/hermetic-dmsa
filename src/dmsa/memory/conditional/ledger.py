"""与 CodingMemory 共享事务锁及版本计数的领域事实读写。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict

from dmsa.memory.adapters.scope_frame import read_frame
from dmsa.memory.coding.ids import scope_key
from dmsa.memory.coding.models import CodingMemoryConflictError as Conflict
from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.coding.models import require_identifier, require_optional_identifier
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.conditional.bridge import bind_source, definitions, read_adaptive
from dmsa.memory.conditional.decision import decide, resolve, scrub, simulate
from dmsa.memory.conditional.pipeline import authorize, from_frame
from dmsa.memory.conditional.ranges import compile_scope, unpack
from dmsa.memory.conditional.registry import FieldRegistry
from dmsa.memory.conditional.types import Answer, Change, Fact, Grant, Plan, Probe
from dmsa.memory.conditional.writer import interpret


def _dump(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


class DomainMemory(FieldRegistry):
    """独立领域视图，模型永远没有提交权限。"""

    def bind(self, change: Change) -> Change:
        """按来源请求和主体绑定全部已审核字段，保留定义版本。"""
        if not isinstance(change, Change) or not isinstance(change.where, dict):
            raise Invalid("expected a structured change")
        with self._tx():
            return bind_source(read_adaptive(self.store.db, self.partition), change)

    def extract(self, text: str, *, source: str, complete: Callable[[str, str], str]) -> Change:
        """模型只提议修改和字段，待核准定义先入候选表。"""
        fields = self.fields()
        result, definitions = interpret(text, source, fields, complete)
        self._register(definitions, source)
        return result

    def prepare(
        self,
        request_id: str,
        text: str,
        *,
        source: str,
        complete: Callable[[str, str], str],
        grants: tuple[Grant, ...],
        probes: tuple[Probe, ...] = (),
        compact: bool = False,
    ) -> tuple[Change, Grant, Plan]:
        """从短段生成提案、选择独立授权、模拟查询。事实仍须调用方决定提交。"""
        require_identifier(request_id, "request_id")
        require_identifier(source, "source")
        if (
            type(compact) is not bool
            or not isinstance(grants, tuple)
            or not grants
            or any(not isinstance(g, Grant) for g in grants)
        ):
            raise Invalid("expected separate grants and boolean compact flag")
        if compact:
            frame = read_frame(text, list(self.fields()), complete)
            candidate = from_frame(frame, source)
        else:
            candidate = self.extract(text, source=source, complete=complete)
        change, grant = authorize(candidate, grants)
        return change, grant, self.preview(request_id, change, grant, probes=probes)

    def _history(
        self, subject: str, attribute: str, unit: str, rev: int
    ) -> tuple[list[Fact], bool]:
        require_identifier(subject, "subject")
        require_identifier(attribute, "attribute")
        if unit != "":
            require_identifier(unit, "unit")
        rows = self.store.db.execute(
            "SELECT payload,multiple FROM domain_events WHERE user_id=? AND domain=? "
            "AND subject=? AND attribute=? AND unit=? AND version<=? AND payload IS NOT NULL "
            "ORDER BY version",
            (*self.partition, subject, attribute, unit, rev),
        )
        history: list[Fact] = []
        multiple = False
        for row in rows:
            data = json.loads(row[0])
            data["where"] = unpack(data["where"])
            history.append(Fact(**data))
            multiple = bool(row[1])
        return history, multiple

    def search(
        self,
        subject: str,
        attribute: str,
        context: dict[str, str],
        *,
        unit: str = "",
        known_rev: int | None = None,
    ) -> Answer:
        """按版本载入字段及可见事实，缺少维度时返回条件分支。"""
        if not isinstance(context, dict):
            raise Invalid("invalid query context")
        with self._tx():
            rev = self._revision() if known_rev is None else known_rev
            fields = self._registry(rev)
            fields.update(definitions(read_adaptive(self.store.db, self.partition), history=True))
            point = compile_scope(fields, dict(context), point=True)
            history, multiple = self._history(subject, attribute, unit, rev)
            return resolve(fields, history, point, multiple)

    def preview(
        self, request_id: str, change: Change, grant: Grant, *, probes: tuple[Probe, ...] = ()
    ) -> Plan:
        """只读取快照，返回拟生效的范围和用于提交的版本。"""
        return self._apply(request_id, change, grant, probes, None)

    def add(
        self,
        request_id: str,
        change: Change,
        grant: Grant,
        *,
        expected_revision: int,
        probes: tuple[Probe, ...] = (),
    ) -> Plan:
        """在写锁内重算和验证，通过后原子提交。"""
        if type(expected_revision) is not int or expected_revision < 0:
            raise Invalid("invalid snapshot")
        return self._apply(request_id, change, grant, probes, expected_revision)

    def _apply(
        self, key: str, c: Change, g: Grant, probes: tuple[Probe, ...], expected: int | None
    ) -> Plan:
        require_identifier(key, "request_id")
        if not isinstance(c, Change) or not isinstance(g, Grant):
            raise Invalid("expected Change and Grant")
        if not isinstance(c.where, dict) or any(not isinstance(k, str) for k in c.where):
            raise Invalid("invalid condition object")
        if not isinstance(probes, tuple) or any(
            not isinstance(p, Probe)
            or not isinstance(p.context, dict)
            or (
                p.expected is not None
                and (
                    not isinstance(p.expected, tuple)
                    or any(not isinstance(v, str) for v in p.expected)
                )
            )
            for p in probes
        ):
            raise Invalid("expected a tuple of probes")
        try:
            payload = _dump([asdict(c), asdict(g)])
        except (TypeError, ValueError, RecursionError) as exc:
            raise Invalid("invalid request") from exc
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with self._tx(write=expected is not None) as db:
            row = db.execute(
                "SELECT digest,receipt FROM domain_events WHERE user_id=? "
                "AND domain=? AND request=?",
                (*self.partition, key),
            ).fetchone()
            if row:
                if row[0] != digest or not row[1]:
                    raise Conflict("request key already used")
                receipt = json.loads(row[1])
                receipt["where"] = unpack(receipt["where"])
                return Plan(**receipt)
            rev = self._revision()
            if expected is not None and rev != expected:
                raise Conflict("stale snapshot")
            fields = self._registry()
            adaptive = read_adaptive(db, self.partition)
            if c.schema_version is not None:
                if adaptive.version != c.schema_version or bind_source(adaptive, c) != c:
                    raise Conflict("stale adaptive binding")
            elif any(k.startswith("@") for k in c.where):
                raise Invalid("use bind for adaptive fields")
            fields.update(definitions(adaptive))
            history, multiple = self._history(c.subject, c.attribute, c.unit, rev)
            if any(k not in fields for f in history for k in f.where):
                raise Conflict("retired field needs review")
            if history and multiple != c.multiple:
                raise Conflict("attribute cardinality mismatch")
            event = decide(fields, history, c, g, key, rev + 1)
            count = simulate(fields, history, event, c.multiple, probes)
            plan = Plan(event.action, event.target, event.where, rev, rev + 1, count)
            if expected is None:
                return plan
            if self._next() != event.revision:
                raise Conflict("revision mismatch")
            if event.action == "delete":
                marker = next(
                    (f for f in scrub(history, event.target) if f.key == event.target), None
                )
                db.execute(
                    "UPDATE domain_events SET payload=?,receipt=NULL,digest=NULL "
                    "WHERE user_id=? AND domain=? AND request=?",
                    (_dump(asdict(marker)) if marker else None, *self.partition, event.target),
                )
            db.execute(
                "INSERT INTO domain_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *self.partition,
                    key,
                    digest,
                    c.subject,
                    c.attribute,
                    c.unit,
                    c.multiple,
                    event.revision,
                    event.action,
                    event.target,
                    _dump(asdict(event)) if event.action != "delete" else None,
                    _dump(asdict(plan)),
                ),
            )
            return plan


class ConditionApi:
    """提供领域记忆入口。"""

    store: CodingStore

    def conditions(self, user_id: str, domain: str, repo: str = "") -> DomainMemory:
        """使用与普通写入一致的分区边界，按需建立领域表。"""
        require_identifier(user_id, "user_id")
        require_optional_identifier(repo, "repo")
        require_identifier(domain, "domain")
        return DomainMemory(self.store, scope_key(user_id, repo), domain)
