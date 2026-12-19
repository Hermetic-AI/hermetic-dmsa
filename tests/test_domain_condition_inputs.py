"""领域转换、模型输出、已审核候选和回放测试。"""

import json
from dataclasses import replace

import pytest

from dmsa.memory import (
    AdaptiveSchema,
    Change,
    CodingMemory,
    DomainField,
    Grant,
    Interval,
    SourceMessage,
)
from dmsa.memory import (
    CodingMemoryConflictError as Conflict,
)
from dmsa.memory import (
    CodingMemoryValidationError as Invalid,
)


def test_code_fields_and_aliases() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("user", "code", "repo")
    field = DomainField("runtime", "version", "实际解释器", "observed")
    a = d.propose(field, source="r1")
    assert d.propose(field, source="r1") == a
    assert d.fields(pending=True) == {"runtime": field}
    with pytest.raises(Invalid):
        d.search("repo", "build", {"runtime": "3.12"})
    b = d.approve("runtime", evidence="运行日志")
    assert d.fields(known_rev=a) == {}
    assert d.fields(known_rev=b) == {"runtime": field}
    d.propose(replace(field, name="python"), source="r2")
    d.approve("python", alias_of="runtime", evidence="同一解释器")
    assert d.fields()["python"] == field
    d.propose(DomainField("minimum", "version", "最低支持", "declared"), source="r3")
    with pytest.raises(Conflict, match="incompatible"):
        d.approve("minimum", alias_of="runtime", evidence="同一天")
    with pytest.raises(Conflict, match="redirect"):
        d.approve("runtime", alias_of="python", evidence="错误")
    c = Change("lib", "tested", "yes", "CI", {"python": Interval("3.9", "3.13")})
    grant = Grant("lib", "tested", "add", {"runtime": Interval("3.10", "3.14")}, "verified")
    p = d.preview("a", c, grant)
    assert p.where == {"runtime": Interval("3.10", "3.13")}
    d.add("a", c, grant, expected_revision=p.before)
    for version, expected in [("3.9", ()), ("3.10", ("yes",)), ("3.12", ("yes",)), ("3.13", ())]:
        assert d.search("lib", "tested", {"python": version}).values == expected
    for bad in [{"python": "3.10", "runtime": "3.10"}, {"python": "3.12rc1"}]:
        with pytest.raises(Invalid):
            d.search("lib", "tested", bad)
    m.close()


def test_device_number_and_lots() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "device")
    for field in (
        DomainField("温度", "number", "工作温度", unit="C"),
        DomainField("批次", "enum", "序列"),
    ):
        d.propose(field, source="s")
        d.approve(field.name, evidence="ok")
    c = Change(
        "设备", "维护周期", "周", "sheet", {"温度": Interval("-20", "35.0"), "批次": ("B", "C")}
    )
    g = Grant("设备", "维护周期", "add", {"批次": ("A", "B")}, "ok")
    plan = d.preview("a", c, g)
    assert plan.where == {"温度": Interval("-20", "35"), "批次": "B"}
    d.add("a", c, g, expected_revision=plan.before)
    assert d.search("设备", "维护周期", {"温度": "-10.5", "批次": "B"}).values == ("周",)
    assert d.search("设备", "维护周期", {"温度": "35", "批次": "B"}).status == "absent"
    assert d.search("设备", "维护周期", {"温度": "0", "批次": "C"}).status == "absent"
    for v in ["NaN", "inf", " ", "10C"]:
        with pytest.raises(Invalid):
            d.search("设备", "维护周期", {"温度": v})
    m.close()


def test_table_region() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "表格")
    d.propose(DomainField("行键", "enum", "原表行号"), source="table")
    d.approve("行键", evidence="原表")
    c = Change("表一", "价格", "80", "image#p1:box2", {"行键": ("A", "B")})
    g = Grant("表一", "价格", "add", {}, "确认")
    d.add("a", c, g, expected_revision=d.preview("a", c, g).before)
    b = replace(c, value="95", intent="replace", where={"行键": "B"}, source="image#p2:box4")
    g = replace(g, intent="replace")
    d.add("b", b, g, expected_revision=d.preview("b", b, g).before)
    assert d.search("表一", "价格", {"行键": "A"}).values == ("80",)
    assert d.search("表一", "价格", {"行键": "B"}).facts[0].source == "image#p2:box4"
    m.close()


def test_injected_model_pipeline() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "chat")
    text = "小张把主题改成蓝色，仅限本次会议。"
    fact = "主题改成蓝色"
    quote = "本次会议"
    term = {
        "quote": quote,
        "name": "occasion",
        "value": quote,
        "kind": "enum",
        "role": "applies",
        "unit": "",
        "meaning": "适用场合",
    }
    scan = {"items": [quote]}
    link = {"facts": [fact], "links": [{"condition": quote, "role": "限制", "fact": fact}]}
    payload = {
        "fact": fact,
        "subject": "小张",
        "attribute": "主题",
        "value": "蓝色",
        "intent": "replace",
        "intent_quote": "改成",
        "unit": "",
        "conditions": [term],
    }
    for last in [
        {**payload, "conditions": []},
        {**payload, "fact": text},
        {**payload, "conditions": [{**term, "kind": "version"}]},
        {**payload, "conditions": [{**term, "value": "其他会议"}]},
        {**payload, "fact": "未知"},
        {**payload, "value": "橙色"},
        {**payload, "intent": "delete"},
    ]:
        bad = iter([scan, link, last])
        with pytest.raises(Invalid):
            d.extract(
                text, source="chat2", complete=lambda _p, _t, answers=bad: json.dumps(next(answers))
            )
    assert not d.fields(pending=True)
    calls = iter([scan, link, payload])
    change = d.extract(text, source="chat2", complete=lambda _p, _t: json.dumps(next(calls)))
    assert change.intent == "replace"
    assert "occasion" in d.fields(pending=True)
    grant = Grant("小张", "主题", "replace", {}, "本人确认")
    with pytest.raises(Invalid):
        d.preview("b", change, grant)
    rev = d.approve("occasion", evidence="确认语义")
    old = Change("小张", "主题", "白色", "chat1", {})
    p = d.add("a", old, replace(grant, intent="add"), expected_revision=rev)
    d.add("b", change, grant, expected_revision=p.revision)
    assert d.search("小张", "主题", {"occasion": "本次会议"}).values == ("蓝色",)
    assert d.search("小张", "主题", {"occasion": "其他"}).values == ("白色",)
    m.close()


def test_schema_to_revision_retire_and_replay() -> None:
    m = CodingMemory(":memory:")
    d = m.conditions("u", "code")
    schema = AdaptiveSchema(m, "u", "code")
    m.add("msg", "u", "s", [SourceMessage("user", "T1 运行版本 3.12 测试通过")])
    row = {
        "subject": "T1",
        "role": "observed",
        "kind": "version",
        "unit": "",
        "op": "eq",
        "state": "bound",
        "name": "运行版本",
        "meaning": "实测版本",
        "value": "3.12",
        "quote": "T1 运行版本 3.12",
    }
    cid = schema.discover("msg", lambda _: json.dumps([row]))[0]["id"]
    c = Change("T1", "测试", "通过", "msg", {})
    with pytest.raises(Invalid):
        d.bind(c)
    event = schema.publish(cid, version=schema.preview(cid)["version"], reason="检查过原文")
    bound = d.bind(c)
    field = "@" + event["field"]
    assert bound.where == {field: "3.12"}
    g = Grant("T1", "测试", "add", {}, "确认")
    p = d.preview("a", bound, g)
    d.add("a", bound, g, expected_revision=p.before)
    assert d.search("T1", "测试", {field: "3.12"}).values == ("通过",)
    assert not d.search("T1", "测试", {field: "3.11"}).values
    schema.retire(event["field"], version=event["version"], reason="换定义")
    with pytest.raises(Conflict, match="stale"):
        d.preview("b", bound, g)
    with pytest.raises(Invalid):
        d.bind(c)
    assert d.search("T1", "测试", {field: "3.12"}, known_rev=p.revision).values == ("通过",)
    m.close()
