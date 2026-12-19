"""领域字段注册、隔离、回放与反例。"""

import json
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from dmsa.memory import AdaptiveSchema, CodingMemory, CodingMemoryValidationError, SourceMessage

Error = CodingMemoryValidationError


@pytest.fixture
def memory() -> Iterator[CodingMemory]:
    m = CodingMemory(":memory:")
    yield m
    m.close()


def add(m: CodingMemory, rid: str, text: str) -> None:
    m.add(rid, "u", "s", [SourceMessage("user", text, 1700000000)])


def item(
    subject: str = "T1", name: str = "运行版本", value: str = "3.12", **kwargs: str
) -> dict[str, str]:
    row = {
        "subject": subject,
        "name": name,
        "meaning": name,
        "role": "observed",
        "kind": "version",
        "unit": "",
        "op": "eq",
        "state": "bound",
        "value": value,
        "quote": f"{subject} {name} {value}".strip(),
    }
    return {**row, **kwargs}


def propose(m: CodingMemory, a: AdaptiveSchema, rid: str, **kw: str) -> str:
    data = item(**kw)
    add(m, rid, data["quote"])
    return str(a.discover(rid, lambda _: json.dumps([data]))[0]["id"])


def test_evolution(tmp_path: Path) -> None:
    path = tmp_path / "scope.sqlite"
    m = CodingMemory(path)
    a = AdaptiveSchema(m, "u", "software")
    c = propose(m, a, "a")
    assert a.preview(c)["action"] == "create"
    event = a.publish(c, version=a.preview(c)["version"], reason="审核定义")
    field = event["field"]
    b = propose(m, a, "b", subject="T2", name="解释器版本", value="3.13")
    assert a.preview(b)["action"] == "review"
    alias = a.publish(b, version=a.preview(b)["version"], reason="等义", target=field)
    assert alias["action"] == "alias"
    assert a.catalog()["fields"][field]["aliases"] == ["解释器版本"]
    assert [v["match"] for v in a.search(field, actual="3.13")] == [False, True]
    assert len(a.search(field, as_of=event["version"])) == 1
    d = propose(m, a, "d", subject="T3", name="解释器版本", value="3.10")
    assert a.preview(d)["action"] == "reuse"
    with pytest.raises(Error, match="stale"):
        a.publish(d, version=alias["version"], target=field, reason="迟到")
    split = a.publish(b, version=a.preview(b)["version"], reason="重新拆分")
    assert a.search(field, subject="T2") == []
    assert a.catalog()["fields"][field]["aliases"] == []
    assert a.catalog(alias["version"])["fields"][field]["aliases"] == ["解释器版本"]
    assert a.search(split["field"], subject="T2")[0]["value"] == "3.13"
    a.retire(field, version=split["version"], reason="停用")
    m.close()
    m = CodingMemory(path)
    a = AdaptiveSchema(m, "u", "software")
    assert not a.search(field)
    assert len(a.search(field, as_of=alias["version"])) == 2
    assert a.history()[-1]["reason"] == "停用"
    m.close()


@pytest.mark.parametrize(
    "changes",
    [{"role": "declared"}, {"kind": "enum"}, {"unit": "GB"}, {"value": "3.13"}, {"op": "ge"}],
)
def test_block(memory: CodingMemory, changes: dict[str, str]) -> None:
    a = AdaptiveSchema(memory, "u", "software")
    c = propose(memory, a, "1")
    field = a.publish(c, version=a.preview(c)["version"], reason="原始")["field"]
    b = propose(memory, a, "2", name="新字段", **changes)
    e = a.publish(b, version=a.preview(b)["version"], target=field, reason="尝试合并")
    assert e["action"] == "blocked"
    assert e["counterexample"] or e["incompatible"]
    assert len(a.search(field)) == 1
    assert a.preview(b)["bound"] is None


def test_witness(memory: CodingMemory) -> None:
    a = AdaptiveSchema(memory, "u", "software")
    c = propose(memory, a, "1")
    f = a.publish(c, version=a.preview(c)["version"], reason="通过")["field"]
    b = propose(memory, a, "2", name="编译版本")
    e = a.publish(
        b,
        target=f,
        version=a.preview(b)["version"],
        witness=("3.12", "3.13"),
        reason="编译器不随运行环境升级",
    )
    assert e["action"] == "blocked"
    assert a.history()[-1]["counterexample"]["values"] == ["3.12", "3.13"]


def test_scope_and_delete(memory: CodingMemory) -> None:
    a = AdaptiveSchema(memory, "u", "software")
    c = propose(memory, a, "1")
    for another in (
        AdaptiveSchema(memory, "v", "software"),
        AdaptiveSchema(memory, "u", "hardware"),
        AdaptiveSchema(memory, "u", "software", "r"),
    ):
        with pytest.raises(Error, match="unknown candidate"):
            another.preview(c)
        assert not another.history()
    memory.delete_scope("u")
    assert not a.history()
    with pytest.raises(Error, match="not found"):
        a.discover("1", lambda _: "[]")


def test_atomic_rejection(memory: CodingMemory) -> None:
    a = AdaptiveSchema(memory, "u", "software")
    add(memory, "a", item()["quote"])
    for bad in (
        "not JSON",
        "{}",
        json.dumps([item(), item(value="3.13")]),
        json.dumps([item(quote="错误证据")]),
        json.dumps([item(kind="date")]),
    ):

        def invalid_response(_: str, response: str = bad) -> str:
            return response

        with pytest.raises(Error):
            a.discover("a", invalid_response)
        assert not a.history()

    def model(prompt: str) -> str:
        assert "运行版本" in prompt
        return json.dumps([item(), item()])

    assert a.discover("a", model) == a.discover("a", model)
    assert len(a.history()) == 1
    assert len(a.history()[0]["rows"]) == 1


@pytest.mark.parametrize(
    ("kind", "limit", "actual", "op", "expected"),
    [
        ("number", "85", "86", "le", False),
        ("version", "3.9", "3.12", "ge", True),
        ("enum", "Linux", "Windows", "eq", False),
        ("date", "2026-12-01", "2026-12-01", "ge", True),
    ],
)
def test_compare(
    memory: CodingMemory, kind: str, limit: str, actual: str, op: str, expected: bool
) -> None:
    a = AdaptiveSchema(memory, "u", "device")
    c = propose(memory, a, "1", name="规格", kind=kind, value=limit, op=op)
    f = a.publish(c, version=a.preview(c)["version"], reason="测试")["field"]
    assert a.search(f, actual=actual)[0]["match"] is expected
    assert a.search(f)[0]["match"] is None


@pytest.mark.parametrize(("state", "expected"), [("any", True), ("unknown", None), ("na", None)])
def test_missing(memory: CodingMemory, state: str, expected: bool | None) -> None:
    a = AdaptiveSchema(memory, "u", "device")
    c = propose(memory, a, "1", value="", state=state)
    f = a.publish(c, version=a.preview(c)["version"], reason="测试")["field"]
    assert a.search(f, actual="3.12")[0]["match"] is expected


def test_late_response(memory: CodingMemory) -> None:
    a = AdaptiveSchema(memory, "u", "device")
    add(memory, "1", item()["quote"])

    def delayed(_: str) -> str:
        memory.delete_scope("u")
        add(memory, "1", item()["quote"])
        return json.dumps([item()])

    with pytest.raises(Error, match="source changed"):
        a.discover("1", delayed)
    assert not a.history()


def test_vectors_only_rank(memory: CodingMemory) -> None:
    class Vectors:
        dimension = 2

        def embed_batch(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            return [[1.0, 0.0] for _ in texts]

    a = AdaptiveSchema(memory, "u", "test")
    assert a.catalog() == {"version": 0, "fields": {}, "pending": []}
    c = propose(memory, a, "1")
    assert a.catalog()["pending"][0]["id"] == c
    a.publish(c, version=a.preview(c)["version"], reason="原始")
    b = propose(memory, a, "2", name="另一个版本", role="declared")
    result = a.preview(b, embedder=Vectors())
    assert result["options"][0]["semantic"] == 1.0
    assert result["options"][0]["incompatible"] == ["role"]
    assert result["action"] == "review"


def test_model_contract(memory: CodingMemory, monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import urllib.request

    from dmsa.memory import local_extractor

    def fake(req: urllib.request.Request, timeout: int) -> io.BytesIO:
        assert req.full_url == "http://127.0.0.1:11434/api/generate"
        assert isinstance(req.data, bytes)
        assert json.loads(req.data)["format"]["type"] == "array"
        return io.BytesIO(json.dumps({"response": json.dumps([item()])}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    a = AdaptiveSchema(memory, "u", "demo")
    add(memory, "a", item()["quote"])
    assert a.discover("a", local_extractor("local"))[0]["value"] == "3.12"


def test_joint(memory: CodingMemory) -> None:
    a = AdaptiveSchema(memory, "u", "software")
    os = item(name="操作系统", kind="enum", value="Linux")
    add(memory, "joint", item()["quote"] + "，" + os["quote"])
    first, second = a.discover("joint", lambda _: json.dumps([item(), os]))
    cid = first["id"]
    version = a.publish(cid, version=a.preview(cid)["version"], reason="版本")["field"]
    assert a.evaluate(cid, {version: "3.12"})["match"] is None
    platform = a.publish(second["id"], version=a.preview(cid)["version"], reason="系统")["field"]
    context = {version: "3.12", platform: "Linux"}
    assert a.evaluate(cid, context)["match"] is True
    assert a.evaluate(cid, {version: "3.12"})["match"] is None
    assert a.evaluate(cid, {version: "3.13"})["match"] is False
    assert a.evaluate(cid, {**context, "unknown": "v"})["match"] is None
    b = propose(memory, a, "another", subject="T2")
    a.publish(b, version=a.preview(b)["version"], reason="核准", target=version)
    assert a.evaluate(b, context)["match"] is None
    old = a.catalog()["version"]
    a.reject(b, version=old, reason="证据不支持")
    assert not a.search(version, subject="T2")
    assert a.search(version, subject="T2", as_of=old)
    with pytest.raises(Error, match="unknown candidate"):
        a.preview(b)
