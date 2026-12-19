"""按用户、仓库和领域隔离的字段注册与历史解释。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict

from dmsa.memory.coding.models import CodingMemoryConflictError as Conflict
from dmsa.memory.coding.models import CodingMemoryError, require_identifier
from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.conditional.ranges import Registry
from dmsa.memory.conditional.types import DomainField
from dmsa.memory.kernel.support_progress_store import allocate_revision

DDL = (
    """CREATE TABLE IF NOT EXISTS domain_fields(
    user_id TEXT,domain TEXT,name TEXT,version INTEGER,definition TEXT,
    canonical TEXT,source TEXT,PRIMARY KEY(user_id,domain,name,version))""",
    """CREATE TABLE IF NOT EXISTS domain_events(
    user_id TEXT,domain TEXT,request TEXT,digest TEXT,subject TEXT,attribute TEXT,
    unit TEXT,multiple INTEGER,version INTEGER,action TEXT,target TEXT,
    payload TEXT,receipt TEXT,PRIMARY KEY(user_id,domain,request))""",
    """CREATE INDEX IF NOT EXISTS domain_lookup ON
    domain_events(user_id,domain,subject,attribute,unit,version)""",
)


class FieldRegistry:
    """字段提名不会自动升级为可执行条件。"""

    def __init__(self, store: CodingStore, scope: str, domain: str) -> None:
        """绑定现有连接，不另开数据库。"""
        self.store = store
        self.scope = scope
        self.domain = domain
        self.partition = (scope, domain)
        with self._tx(write=True) as db:
            for statement in DDL:
                db.execute(statement)

    @contextmanager
    def _tx(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = self.store.db
        try:
            with self.store.lock:
                if db.in_transaction:
                    raise Conflict("nested conditional operation")
                with db:
                    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                    yield db
        except sqlite3.Error as exc:
            raise CodingMemoryError("conditional storage operation failed") from exc

    def _definitions(self, rev: int | None = None) -> dict[str, tuple[DomainField, str]]:
        if rev is not None and (type(rev) is not int or not 0 <= rev < 2**63):
            raise Invalid("invalid revision")
        rows = self.store.db.execute(
            "SELECT name,definition,canonical FROM domain_fields WHERE user_id=? AND domain=? "
            "AND version<=? ORDER BY version",
            (*self.partition, self._revision() if rev is None else rev),
        )
        return {r[0]: (DomainField(**json.loads(r[1])), r[2]) for r in rows}

    def _registry(self, rev: int | None = None) -> Registry:
        defs = self._definitions(rev)
        return {name: defs[canonical][0] for name, (_, canonical) in defs.items() if canonical}

    def _revision(self) -> int:
        return self.store.revision(self.scope)

    def _next(self) -> int:
        rev = allocate_revision(self.store.db, self.scope)
        self.store.db.execute(
            "UPDATE metadata SET value=CAST(value AS INTEGER)+1 WHERE key='corpus_generation'"
        )
        return rev

    def fields(self, *, pending: bool = False, known_rev: int | None = None) -> Registry:
        """按历史版本查看可用映射或待核准定义。"""
        with self._tx():
            if pending:
                return {k: f for k, (f, name) in self._definitions(known_rev).items() if not name}
            return self._registry(known_rev)

    def propose(self, field: DomainField, *, source: str) -> int:
        """保存新概念。相同提名幂等，不允许同名变义。"""
        return self._register((field,), source)

    def _register(self, fields: tuple[DomainField, ...], source: str) -> int:
        require_identifier(source, "source")
        with self._tx(write=True) as db:
            defs = self._definitions()
            rev = self._revision()
            for field in fields:
                if not isinstance(field, DomainField):
                    raise Invalid("expected DomainField")
                if field.name.startswith("@"):
                    raise Invalid("reserved adaptive field prefix")
                old = defs.get(field.name)
                if old is not None:
                    if old[0] != field:
                        raise Conflict("definition changed; use a distinct field")
                    continue
                rev = self._next()
                db.execute(
                    "INSERT INTO domain_fields VALUES (?,?,?,?,?,?,?)",
                    (*self.partition, field.name, rev, json.dumps(asdict(field)), "", source),
                )
                defs[field.name] = (field, "")
            return rev

    def approve(self, name: str, *, evidence: str, alias_of: str = "") -> int:
        """核准新字段或等义别名。已发布的含义不可原地修改。"""
        require_identifier(name, "name")
        require_identifier(evidence, "evidence")
        require_identifier(alias_of or name, "canonical")
        with self._tx(write=True) as db:
            defs = self._definitions()
            if name not in defs:
                raise Invalid("field has not been proposed")
            field, old = defs[name]
            canonical = alias_of or name
            if old:
                if old != canonical:
                    raise Conflict("cannot redirect a published field")
                return self._revision()
            if alias_of:
                if alias_of not in defs or defs[alias_of][1] != alias_of:
                    raise Invalid("alias needs an approved canonical field")
                target = defs[alias_of][0]
                if {**asdict(field), "name": target.name} != asdict(target):
                    raise Conflict("incompatible type, meaning, unit or role")
            rev = self._next()
            db.execute(
                "INSERT INTO domain_fields VALUES (?,?,?,?,?,?,?)",
                (*self.partition, name, rev, json.dumps(asdict(field)), canonical, evidence),
            )
            return rev
