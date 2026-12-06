"""结构化输出残缺载荷的收紧档回退。"""

import io
import json

import pytest

from benchmarks.coding import generation_cache
from benchmarks.coding.generation_cache import FALLBACK_KEY, cap_replacement, generate
from dmsa.errors import DMSAError

URL = "http://127.0.0.1:11434/api/"
SCHEMA = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "replacement": {"type": "string"},
                },
                "required": ["file", "replacement"],
            },
        }
    },
    "required": ["edits"],
}
NO_REPLACEMENT = {"type": "object", "properties": {"at": {"type": "string"}}}


def _ok(label: str = "") -> dict:
    payload = {"response": "{}", "prompt_eval_count": 7, "eval_count": 3, "done": True}
    if label:
        payload["marker"] = label
    return payload


def _malformed() -> dict:
    return {"response": '{"edits": [', "done": False}


def _cap_of(request) -> int | None:
    """从请求体里读出 replacement 的 maxLength；没有则返回 None。"""
    schema = json.loads(request.data)["format"]
    return schema["properties"]["edits"]["items"]["properties"]["replacement"].get("maxLength")


def _run(cache, schema=SCHEMA, limit=512):
    return generate("p", "model", cache, limit, model="m", url=URL, schema=schema)


def test_cap_replacement_adds_max_length_without_mutating_the_input():
    """正常路径：只改名为 replacement 的字符串属性，且不改动传入的 schema。"""
    capped = cap_replacement(SCHEMA, 600)
    assert capped is not None
    item = capped["properties"]["edits"]["items"]["properties"]
    assert item["replacement"]["maxLength"] == 600
    assert item["file"] == {"type": "string"}
    original = SCHEMA["properties"]["edits"]["items"]["properties"]["replacement"]
    assert "maxLength" not in original


def test_cap_replacement_returns_none_without_a_replacement_property():
    """边界：schema 里没有 replacement 时无法收紧，必须返回 None 而不是造一个。"""
    assert cap_replacement(NO_REPLACEMENT, 600) is None


def test_cap_replacement_ignores_a_non_string_replacement():
    """边界：replacement 不是字符串时不加 maxLength。"""
    schema = {"properties": {"replacement": {"type": "integer"}}}
    assert cap_replacement(schema, 600) is None


def test_fallback_ladder_recovers_a_malformed_primary(tmp_path, monkeypatch):
    """正常路径：原样重发全部缺 usage 后，第一档收紧档拿到完整载荷并记下档位。"""
    bodies: list[bytes] = []

    def fake_urlopen(request, timeout):
        bodies.append(request.data)
        cap = _cap_of(request)
        if cap is None:
            return io.BytesIO(json.dumps(_malformed()).encode())
        return io.BytesIO(json.dumps(_ok(f"cap{cap}")).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    key, output = _run(tmp_path)
    assert output[FALLBACK_KEY] == "max_length_600"
    assert output["marker"] == "cap600"
    assert (tmp_path / (key + ".json")).exists()
    assert len(bodies) == generation_cache.ATTEMPTS + 1


def test_fallback_walks_down_when_the_first_cap_also_fails(tmp_path, monkeypatch):
    """正常路径：第一档收紧档也缺 usage 时继续往下一档走。"""
    seen: list[int | None] = []

    def fake_urlopen(request, timeout):
        cap = _cap_of(request)
        seen.append(cap)
        if cap in (None, 600):
            return io.BytesIO(json.dumps(_malformed()).encode())
        return io.BytesIO(json.dumps(_ok(f"cap{cap}")).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    _, output = _run(tmp_path)
    assert output[FALLBACK_KEY] == "max_length_400"
    assert seen == [None, None, None, 600, 400]


def test_exhausted_ladder_raises_with_the_tried_labels(tmp_path, monkeypatch):
    """异常路径：所有档位都缺 usage 时报错，并写明试过哪些档。"""
    monkeypatch.setattr(
        generation_cache,
        "urlopen",
        lambda request, timeout: io.BytesIO(json.dumps(_malformed()).encode()),
    )
    with pytest.raises(DMSAError) as excinfo:
        _run(tmp_path)
    text = str(excinfo.value)
    assert "fallback ladder exhausted" in text
    assert "max_length_600" in text
    assert "max_length_200" in text


def test_schema_without_replacement_keeps_the_original_failure(tmp_path, monkeypatch):
    """边界：没有 replacement 可收紧时只发原样请求，报错文案与旧行为一致。"""
    calls: list[int] = []

    def fake_urlopen(request, timeout):
        calls.append(1)
        return io.BytesIO(json.dumps(_malformed()).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    with pytest.raises(DMSAError) as excinfo:
        _run(tmp_path, schema=NO_REPLACEMENT)
    assert calls == [1] * generation_cache.ATTEMPTS
    assert "fallback ladder" not in str(excinfo.value)


def test_cached_fallback_entry_is_reused_after_the_failing_primary(tmp_path, monkeypatch):
    """边界：收紧档已缓存时，第二次调用只重发会失败的原样请求，不再重跑收紧档。"""
    calls: list[int | None] = []

    def fake_urlopen(request, timeout):
        cap = _cap_of(request)
        calls.append(cap)
        if cap is None:
            return io.BytesIO(json.dumps(_malformed()).encode())
        return io.BytesIO(json.dumps(_ok(f"cap{cap}")).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    _run(tmp_path)
    first = len(calls)
    key, output = _run(tmp_path)
    assert len(calls) - first == generation_cache.ATTEMPTS
    assert output[FALLBACK_KEY] == "max_length_600"
    assert (tmp_path / (key + ".json")).exists()


def test_primary_success_never_marks_a_fallback(tmp_path, monkeypatch):
    """正常路径：原样请求就成功时不写档位标记，缓存内容与旧行为一致。"""
    monkeypatch.setattr(
        generation_cache,
        "urlopen",
        lambda request, timeout: io.BytesIO(json.dumps(_ok()).encode()),
    )
    key, output = _run(tmp_path)
    assert FALLBACK_KEY not in output
    cached = json.loads((tmp_path / (key + ".json")).read_text("utf8"))
    assert FALLBACK_KEY not in cached
