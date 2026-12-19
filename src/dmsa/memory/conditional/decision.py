"""按范围选择旧事实，在内存副本上模拟读操作。"""

from __future__ import annotations

from dataclasses import replace

from dmsa.memory.coding.models import CodingMemoryConflictError as Conflict
from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.coding.models import require_identifier
from dmsa.memory.conditional.ranges import Registry, compile_scope, intersect, witnesses
from dmsa.memory.conditional.types import Answer, Change, Fact, Grant, Probe, Where


def resolve(fields: Registry, history: list[Fact], point: Where, multiple: bool) -> Answer:
    """逆序判断当前点的覆盖关系。更正永久取代旧值，例外撤回时解除遮挡。"""
    missing: set[str] = set()
    hidden: set[str] = set()
    covered: set[str] = set()
    areas = {f.key: f.where for f in history}
    found = []
    for f in reversed(history):
        if intersect(fields, point, f.where) is None:
            continue
        unknown = f.where.keys() - point.keys()
        if f.key in hidden:
            if f.target and (f.action == "replace" or f.key in covered):
                hidden.add(f.target)
                if f.key in covered:
                    covered.add(f.target)
            continue
        covers_target = bool(f.target) and f.where == areas.get(f.target)
        if f.action != "retract" or not covers_target:
            missing.update(unknown)
        if f.target and (not unknown or covers_target):
            hidden.add(f.target)
            if f.action != "retract":
                covered.add(f.target)
        if f.action not in ("retract", "delete"):
            found.append(f)
    status = "certain" if found else "absent"
    if missing:
        status = "conditional"
    elif not multiple and len({f.value for f in found}) > 1:
        status = "conflict"
    return Answer(status, tuple(found), tuple(sorted(missing)))


def _validate(change: Change, grant: Grant) -> None:
    if not isinstance(change, Change) or not isinstance(grant, Grant):
        raise Invalid("expected Change and independent Grant")
    if change.intent not in ("add", "replace", "retract", "delete"):
        raise Invalid("unsupported intent")
    if type(change.multiple) is not bool:
        raise Invalid("invalid cardinality")
    for key in ("subject", "attribute", "source"):
        require_identifier(getattr(change, key), key)
    for name in ("target", "unit"):
        if getattr(change, name) != "":
            require_identifier(getattr(change, name), name)
    require_identifier(grant.approval, "approval")
    if any(
        getattr(change, k) != getattr(grant, k)
        for k in ("subject", "attribute", "unit", "intent", "target")
    ):
        raise Invalid("approval does not cover this request")
    if change.intent in ("retract", "delete"):
        if change.value != "" or not change.target:
            raise Invalid("withdrawal requires an exact target and empty value")
    else:
        require_identifier(change.value, "value")
    if change.intent == "add" and change.target:
        raise Invalid("add cannot supersede an existing record")


def decide(
    fields: Registry, history: list[Fact], change: Change, grant: Grant, key: str, rev: int
) -> Fact:
    """旧记录、提议和授权三者分别求交。多候选时禁止盲选。"""
    _validate(change, grant)
    proposed = compile_scope(fields, change.where)
    permitted = compile_scope(fields, grant.where)
    area = intersect(fields, proposed, permitted)
    if area is None:
        raise Invalid("outside approved range")
    event = Fact(
        key, change.value, change.source, grant.approval, area, rev, change.intent, change.target
    )
    candidates = []
    cancelled = {
        r.target
        for r in history
        if r.action == "retract" and any(f.key == r.target and f.where == r.where for f in history)
    }
    for old in history:
        if old.action in ("retract", "delete"):
            continue
        common = intersect(fields, area, old.where)
        if common is None:
            continue
        if change.intent != "delete" and any(
            r.action in ("replace", "retract", "except")
            and (r.action != "except" or r.key not in cancelled)
            and r.target == old.key
            and intersect(fields, r.where, common) == common
            for r in history
        ):
            continue
        candidates.append((old, common))
    if change.intent == "add":
        if not change.multiple and any(f.value != change.value for f, _ in candidates):
            raise Conflict("overlapping single-valued facts need an explicit correction")
        return event
    if change.target:
        candidates = [pair for pair in candidates if pair[0].key == change.target]
    if len(candidates) != 1:
        raise Conflict("missing or ambiguous target")
    old, common = candidates[0]
    if change.intent == "delete" and (
        common != old.where or any(f.target == old.key for f in history)
    ):
        raise Conflict("delete needs full authority over a leaf fact")
    if change.intent == "replace" and any(
        x.target == old.key and intersect(fields, x.where, common) is not None
        for x in history
        if x.action != "except" or x.key not in cancelled
    ):
        raise Conflict("target has overlapping revisions; split the proposal")
    if change.intent == "replace" and common != old.where:
        event = replace(event, action="except")
    return replace(event, target=old.key, where=common)


def scrub(history: list[Fact], target: str) -> list[Fact]:
    """删除替换记录时保留匿名撤回标记，避免已作废的值重新露出。"""
    result = []
    for f in history:
        if f.key != target:
            result.append(f)
        elif f.action == "replace":
            result.append(replace(f, action="retract", source="", approval="", value=""))
    return result


def simulate(
    fields: Registry, history: list[Fact], event: Fact, multiple: bool, probes: tuple[Probe, ...]
) -> int:
    """在提交前核对相邻点与独立查询，失败不分配新版本。"""
    after = [*history, event]
    if event.action == "delete":
        after = scrub(history, event.target)
    samples = witnesses(fields, event.where, [x.where for x in history])
    changed = False
    for raw in samples:
        point = compile_scope(fields, dict(raw), point=True)
        prior = resolve(fields, history, point, multiple)
        result = resolve(fields, after, point, multiple)
        if intersect(fields, point, event.where) is None:
            if prior != result:
                raise Conflict("out-of-range modification")
            continue
        if result.status == "conflict":
            raise Conflict("revision would cause conflicting answers")
        old_keys = {f.key for f in prior.facts}
        keys = {f.key for f in result.facts}
        if event.target and event.target in keys:
            raise Conflict("old fact remains visible")
        if event.action in ("except", "replace") and event.target not in old_keys:
            raise Conflict("target inactive in part of range")
        if event.value and event.key not in keys:
            raise Conflict("new fact not visible")
        changed |= prior != result
    if not changed and event.action != "delete":
        raise Conflict("no active target")
    for check in probes:
        point = compile_scope(fields, dict(check.context), point=True)
        observed = resolve(fields, after, point, multiple)
        if check.expected is None:
            if observed != resolve(fields, history, point, multiple):
                raise Conflict("protected result changed")
        elif observed.status not in ("certain", "absent") or observed.values != tuple(
            sorted(set(check.expected))
        ):
            raise Conflict("independent probe failed")
    return len(samples) + len(probes)
