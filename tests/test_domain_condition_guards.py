"""独立输入、回滚、边界和本机推理故障测试。"""

import json
from dataclasses import replace
from unittest.mock import patch

import pytest

from dmsa.memory import (
    Change,
    CodingMemory,
    CodingMemoryError,
    DomainField,
    Grant,
    Interval,
    local_condition_writer,
)
from dmsa.memory import CodingMemoryConflictError as Conflict
from dmsa.memory import CodingMemoryValidationError as Invalid
from dmsa.memory.adapters.semantic_conditions import BIND, SCAN


def test_local_stages_and_errors() -> None:
    run = local_condition_writer("model")
    with patch("dmsa.memory.conditional.local.HTTPConnection") as client:
        conn = client.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"done_reason":"stop","message":{"content":"ok"}}'
        for task in [SCAN, BIND, 'prompt\n{"fact":"blue","quotes":["now"]}']:
            assert run(task, "text") == "ok"
        schema = json.loads(conn.request.call_args.args[2])["format"]["properties"]
        assert schema["fact"]["enum"] == ["blue"]
        assert schema["conditions"]["items"]["properties"]["quote"]["enum"] == ["now"]
        response.status = 500
        with pytest.raises(CodingMemoryError, match="unavailable"):
            run(SCAN, "text")
        response.status = 200
        response.read.return_value = b'{"done_reason":"length"}'
        with pytest.raises(CodingMemoryError, match="incomplete"):
            run(SCAN, "text")
        conn.request.side_effect = OSError()
        with pytest.raises(CodingMemoryError, match="failed"):
            run(SCAN, "text")
        assert conn.close.call_count == 6


def test_rollback_on_database_failure() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "orders")
    c = Change("sku", "cost", "10", "doc", {})
    g = Grant("sku", "cost", "add", {}, "verified")
    rev = d.preview("k", c, g).before
    db = m.store.db
    db.execute(
        "CREATE TRIGGER stop_insert BEFORE INSERT ON domain_events "
        "BEGIN SELECT RAISE(ABORT,'forced'); END"
    )
    with pytest.raises(CodingMemoryError, match="storage"):
        d.add("k", c, g, expected_revision=rev)
    assert d.preview("k", c, g).before == rev
    assert d.search("sku", "cost", {}).status == "absent"
    m.close()


def test_partial_retract_repeat_and_new_override() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "device")
    d.propose(DomainField("batch", "enum", "lot"), source="s")
    rev = d.approve("batch", evidence="ok")
    c = Change("dev", "test", "v1", "s", {})
    g = Grant("dev", "test", "add", {}, "approval")
    p = d.add("a", c, g, expected_revision=rev)
    b = replace(c, value="v2", intent="replace", where={"batch": "A"})
    h = replace(g, intent="replace")
    p = d.add("b", b, h, expected_revision=p.revision)
    r = replace(b, intent="retract", target="b", value="")
    p = d.add("r", r, replace(g, intent="retract", target="b"), expected_revision=p.revision)
    assert d.search("dev", "test", {}).status == "certain"
    p = d.add("c", replace(b, value="v3"), h, expected_revision=p.revision)
    d.add("d", replace(b, value="v4"), h, expected_revision=p.revision)
    assert d.search("dev", "test", {"batch": "A"}).values == ("v4",)
    assert d.search("dev", "test", {"batch": "B"}).values == ("v1",)
    m.close()


def test_boundaries() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "device")
    f = DomainField("batch", "enum", "lot")
    d.propose(f, source="s")
    with pytest.raises(Conflict):
        d.propose(replace(f, meaning="other"), source="x")
    with pytest.raises(Invalid):
        d.approve("missing", evidence="ok")
    with pytest.raises(Invalid):
        d.approve("batch", alias_of="missing", evidence="ok")
    with pytest.raises(Invalid):
        d.propose(replace(f, name="@fake"), source="s")
    rev = d.approve("batch", evidence="ok")
    assert d.approve("batch", evidence="ok") == rev
    c = Change("toy", "result", "pass", "s", {})
    g = Grant("toy", "result", "add", {}, "approval")
    for where in [{"batch": Interval("a", "z")}, {"batch": ()}, {"@x": "bad"}, {"batch": None}]:
        with pytest.raises(Invalid):
            d.preview("b", replace(c, where=where), g)
    with pytest.raises(Invalid):
        d.fields(known_rev=-1)
    with pytest.raises(Invalid):
        d.add("b", c, g, expected_revision=-1)
    d.add("a", c, g, expected_revision=rev)
    for bad in [replace(c, multiple=True), replace(c, value="fail")]:
        with pytest.raises(Conflict):
            d.preview("b", bad, g)
    with pytest.raises(Invalid):
        d.preview("b", replace(c, intent="retract"), replace(g, intent="retract"))
    m.close()
