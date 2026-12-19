"""领域条件修订：真实 SQLite、历史、重试、授权、隔离与反例。"""

from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory import (
    Change,
    CodingMemory,
    DomainField,
    DomainMemory,
    Grant,
    Interval,
    Plan,
    Probe,
)
from dmsa.memory import (
    CodingMemoryConflictError as Conflict,
)
from dmsa.memory import (
    CodingMemoryValidationError as Invalid,
)

EAST = {"region": "华东"}
APRIL = Interval("2026-04-01", "2026-05-01")
OLD = Change("差旅", "住宿", "500", "制度", {"region": "华东"}, unit="元/人晚")
NEW = replace(
    OLD, value="650", where={"day": APRIL, "job": "工程师"}, source="通知", intent="replace"
)
POINT = {**EAST, "day": "2026-04-10", "job": "工程师"}


def register(d: DomainMemory) -> None:
    for name, kind in [("region", "enum"), ("job", "enum"), ("day", "date")]:
        d.propose(DomainField(name, kind, name), source="s")
        d.approve(name, evidence="核实")


def grant(c: Change) -> Grant:
    return Grant(c.subject, c.attribute, c.intent, {}, "负责人", c.unit, c.target)


def commit(d: DomainMemory, key: str, c: Change, g: Grant | None = None) -> Plan:
    permit = g or grant(c)
    p = d.preview(key, c, permit)
    result = d.add(key, c, permit, expected_revision=p.before)
    assert p == result
    return p


def test_cross_region(tmp_path: Path) -> None:
    path = tmp_path / "d.sqlite"
    m = CodingMemory(path)
    d = m.conditions("u", "travel", "project")
    register(d)
    a = commit(d, "A", OLD)
    g = replace(grant(NEW), where=EAST)
    checks = (
        Probe(POINT, ("650",)),
        Probe({**POINT, "job": "行政"}),
        Probe({**POINT, "region": "华北"}),
    )
    b = d.preview("B", NEW, g, probes=checks)
    assert b.before == a.revision
    assert b.action == "except"
    assert b.target == "A"
    assert b.where == {**EAST, "day": APRIL, "job": "工程师"}
    assert d.search("差旅", "住宿", POINT, unit=OLD.unit).values == ("500",)
    assert d.add("B", NEW, g, expected_revision=b.before, probes=checks) == b
    assert d.add("B", NEW, g, expected_revision=b.before) == b
    with pytest.raises(Conflict, match="already used"):
        d.add("B", replace(NEW, value="900"), g, expected_revision=b.before)
    m.close()
    m = CodingMemory(path)
    d = m.conditions("u", "travel", "project")
    for day in ["2026-03-31", "2026-04-01", "2026-04-30", "2026-05-01"]:
        for job in ["工程师", "行政"]:
            for region in ["华东", "华北"]:
                ctx = {"day": day, "job": job, "region": region}
                r = d.search("差旅", "住宿", ctx, unit=OLD.unit)
                if region == "华北":
                    assert r.status == "absent"
                elif job == "工程师" and day.startswith("2026-04"):
                    assert r.values == ("650",)
                    assert r.facts[0].source == "通知"
                else:
                    assert r.values == ("500",)
                    assert r.facts[0].key == "A"
    assert d.search("差旅", "住宿", POINT, known_rev=a.revision, unit=OLD.unit).values == ("500",)
    r = d.search("差旅", "住宿", {**EAST, "day": "2026-04-02"}, unit=OLD.unit)
    assert r.status == "conditional"
    assert r.missing == ("job",)
    assert r.values == ("500", "650")
    assert d.search("差旅", "住宿", POINT, unit="元/间晚").status == "absent"
    for view in [
        m.conditions("v", "travel", "project"),
        m.conditions("u", "travel"),
        m.conditions("u", "other", "project"),
    ]:
        assert view.fields() == {}
        assert view.search("差旅", "住宿", {}, unit=OLD.unit).status == "absent"
    m.delete_scope("u")
    assert not d.fields()
    assert not d.search("差旅", "住宿", {}, unit=OLD.unit).facts
    m.close()


def test_missing_job_detected_before_commit() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "travel")
    register(d)
    rev = commit(d, "A", OLD).revision
    bad = replace(NEW, where={"day": APRIL})
    with pytest.raises(Conflict, match="protected"):
        d.add(
            "B", bad, grant(bad), expected_revision=rev, probes=(Probe({**POINT, "job": "行政"}),)
        )
    with pytest.raises(Conflict, match="independent"):
        d.preview("B", NEW, grant(NEW), probes=(Probe(POINT, ("700",)),))
    for c, g in [
        (replace(NEW, where={"job": None}), grant(NEW)),
        (NEW, replace(grant(NEW), approval="")),
        (NEW, replace(grant(NEW), attribute="交通")),
        (NEW, replace(grant(NEW), where={"job": "行政"})),
        (replace(NEW, where={"x": "y"}), grant(NEW)),
    ]:
        with pytest.raises(Invalid):
            d.preview("B", c, g)
    assert d.preview("B", NEW, grant(NEW)).before == rev
    assert commit(d, "B", NEW).revision == rev + 1
    m.close()


def test_revision_race(tmp_path: Path) -> None:
    path = tmp_path / "r.sqlite"
    m, n = CodingMemory(path), CodingMemory(path)
    d, e = m.conditions("u", "d"), n.conditions("u", "d")
    register(d)
    commit(d, "A", OLD)
    b = d.preview("B", NEW, grant(NEW))
    commit(e, "C", replace(NEW, value="700"))
    with pytest.raises(Conflict, match="stale"):
        d.add("B", NEW, grant(NEW), expected_revision=b.before)
    assert d.search("差旅", "住宿", POINT, unit=OLD.unit).values == ("700",)
    m.close()
    n.close()


def test_multi_value_and_exact_target() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "code")
    base = Change("lib", "platform", "Windows", "commit1", {}, multiple=True)
    commit(d, "A", base)
    commit(d, "B", replace(base, value="Linux"))
    c = replace(base, intent="replace", value="Mac")
    with pytest.raises(Conflict, match="ambiguous"):
        d.preview("C", c, grant(c))
    commit(d, "C", replace(c, target="A"))
    assert d.search("lib", "platform", {}).values == ("Linux", "Mac")
    commit(d, "D", replace(c, intent="retract", target="C", value=""))
    assert d.search("lib", "platform", {}).values == ("Linux",)
    m.close()


@pytest.mark.parametrize("op", ["delete", "retract"])
def test_removal_history(op: str) -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "chat")
    c = Change("user", "theme", "blue", "chat1", {})
    commit(d, "a", c)
    b = commit(d, "b", replace(c, value="green", intent="replace"))
    op_c = replace(c, value="", intent=op, target="b")
    commit(d, "c", op_c)
    assert not d.search("user", "theme", {}).facts
    assert d.search("user", "theme", {}, known_rev=b.revision).values == (
        () if op == "delete" else ("green",)
    )
    if op == "delete":
        assert "green" not in str(
            [tuple(row) for row in m.store.db.execute("SELECT * FROM domain_events")]
        )
    m.close()


def test_exception_retraction_and_delete_boundary() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "travel")
    register(d)
    commit(d, "a", OLD)
    commit(d, "b", NEW)
    op = replace(OLD, intent="delete", target="a", value="")
    with pytest.raises(Conflict, match="leaf"):
        d.preview("C", op, grant(op))
    commit(d, "R", replace(op, target="b", intent="retract"))
    assert d.search("差旅", "住宿", POINT, unit=OLD.unit).values == ("500",)
    m.close()
