"""用同一组天然语言候选比较多个独立 SQLite 快照。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from itertools import product
from typing import Any

from dmsa.memory import (
    Answer,
    Change,
    CodingMemory,
    CodingMemoryError,
    CodingMemoryValidationError,
    DomainField,
    DomainMemory,
    Grant,
    Plan,
)
from dmsa.memory.adapters.scope_frame import instruction

from .capture import VOCAB
from .cases import Case


@dataclass(frozen=True)
class Result:
    """每条输入的写入、读回和历史检查，拒绝不推定为正确。"""

    key: str
    arm: str
    reason: str
    written: bool
    correct: bool
    changed_ok: bool
    protected_errors: int
    history_errors: int
    proposal: dict[str, Any] | None
    answers: list[dict[str, Any]]


def _seed(d: DomainMemory, c: Case) -> tuple[int, tuple[Grant, ...]]:
    for name in VOCAB[c.domain]:
        f = DomainField(name, "version" if name.endswith("版本") else "enum", name)
        d.propose(f, source="vocabulary")
        d.approve(name, evidence="benchmark registry")
    old = Change(c.subject, c.attr, c.old, "origin", {})
    grant = Grant(c.subject, c.attr, "add", {}, "initial")
    before = d.add("old", old, grant, expected_revision=d.preview("old", old, grant).before)
    # 同一材料族五种变体均拿到相同的宽权限，既不提供条件也不指定正确动作。
    return before.revision, (
        Grant(c.subject, c.attr, "replace", {}, "editor"),
        Grant(c.subject, c.attr, "retract", {}, "editor", target="old"),
    )


def _gold(c: Case) -> list[str]:
    if c.variant == "pending":
        return ["待"]
    revoke = c.variant == "retract"
    return [
        "撤" if revoke else "改",
        c.subject,
        c.attr,
        "" if revoke else c.new,
        *(f"{k}={v}" for k, v in c.inside.items()),
    ]


def _prepare(
    d: DomainMemory, c: Case, arm: str, raw: str, grants: tuple[Grant, ...]
) -> tuple[Change, Grant, Plan]:
    if arm == "scope":
        if c.variant == "pending":
            raise CodingMemoryValidationError("unresolved evidence")
        revoke = c.variant == "retract"
        g = grants[int(revoke)]
        change = Change(
            c.subject,
            c.attr,
            "" if revoke else c.new,
            "article",
            dict(c.inside),
            "retract" if revoke else "replace",
            target=g.target,
        )
        return change, g, d.preview("new", change, g)

    def completion(task: str, text: str) -> str:
        if task != instruction(VOCAB[c.domain]) or text != c.text:
            raise CodingMemoryError("prompt drift")
        return json.dumps(_gold(c)) if arm == "mapping" else raw

    return d.prepare(
        "new", c.text, source="article", complete=completion, grants=grants, compact=True
    )


def _observed(a: Answer) -> dict[str, Any]:
    return {
        "status": a.status,
        "values": list(a.values),
        "sources": [f.source for f in a.facts],
        "missing": list(a.missing),
    }


def run(c: Case, arm: str, raw: str) -> Result:
    """每格有两个选择，穷举四格并按旧版逐格回读，另查提交的范围与操作。"""
    memory = CodingMemory(":memory:")
    try:
        d = memory.conditions("reader", c.domain)
        rev, grants = _seed(d, c)
        contexts = [
            dict(zip(c.inside, point, strict=True))
            for point in product(*[(v, c.outside[k]) for k, v in c.inside.items()])
        ]
        old = [d.search(c.subject, c.attr, q) for q in contexts]
        if any(a.status != "certain" or a.values != (c.old,) for a in old):
            raise CodingMemoryError("broken initial state")
        receipt = None
        reason = ""
        try:
            change, grant, plan = _prepare(d, c, arm, raw, grants)
            receipt = d.add("new", change, grant, expected_revision=plan.before)
        except CodingMemoryValidationError as exc:
            reason = str(exc)
        except CodingMemoryError as exc:
            reason = str(exc)
            if reason in ("prompt drift", "conditional storage operation failed"):
                raise CodingMemoryError(reason) from exc
        answers = [d.search(c.subject, c.attr, q) for q in contexts]
        past = [d.search(c.subject, c.attr, q, known_rev=rev) for q in contexts]
        pending = c.variant == "pending"
        revoke = c.variant == "retract"
        protected = sum(
            a != b for i, (a, b) in enumerate(zip(answers, old, strict=True)) if i or pending
        )
        historical = sum(a != b for a, b in zip(past, old, strict=True))
        target = answers[0]
        changed_ok = not pending and (
            target.status == "absent"
            if revoke
            else (
                target.status == "certain"
                and target.values == (c.new,)
                and [f.source for f in target.facts] == ["article"]
            )
        )
        if pending:
            decision = receipt is None and reason == "unresolved evidence"
        else:
            decision = (
                receipt is not None
                and receipt.action == ("retract" if revoke else "except")
                and receipt.target == "old"
                and receipt.where == c.inside
                and changed_ok
            )
        correct = decision and not protected and not historical
        if not correct and not reason:
            reason = "unapproved write" if pending else "wrong scope or result"
        return Result(
            c.key,
            arm,
            reason,
            receipt is not None,
            correct,
            changed_ok,
            protected,
            historical,
            asdict(receipt) if receipt else None,
            [_observed(a) for a in answers],
        )
    finally:
        memory.close()
