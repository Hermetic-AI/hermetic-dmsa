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
    assert output[FALLBACK_KEY] == "max_length_610"
    assert output["marker"] == "cap610"
    assert (tmp_path / (key + ".json")).exists()
    assert len(bodies) == generation_cache.ATTEMPTS + 1


def test_fallback_walks_down_when_the_first_cap_also_fails(tmp_path, monkeypatch):
    """正常路径：第一档收紧档也缺 usage 时继续往下一档走。"""
    seen: list[int | None] = []

    def fake_urlopen(request, timeout):
        cap = _cap_of(request)
        seen.append(cap)
        if cap in (None, 610):
            return io.BytesIO(json.dumps(_malformed()).encode())
        return io.BytesIO(json.dumps(_ok(f"cap{cap}")).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    _, output = _run(tmp_path)
    assert output[FALLBACK_KEY] == "max_length_400"
    assert seen == [None, None, None, 610, 400]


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
    assert "max_length_610" in text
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
    """边界：收紧档已缓存且原样档被标记已知失败时，第二次调用零请求直接复用。"""
    calls: list[int | None] = []

    def fake_urlopen(request, timeout):
        cap = _cap_of(request)
        calls.append(cap)
        if cap is None:
            return io.BytesIO(json.dumps(_malformed()).encode())
        return io.BytesIO(json.dumps(_ok(f"cap{cap}")).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    _run(tmp_path)
    assert len(calls) == generation_cache.ATTEMPTS + 1
    key, output = _run(tmp_path)
    assert len(calls) == generation_cache.ATTEMPTS + 1
    assert output[FALLBACK_KEY] == "max_length_610"
    assert (tmp_path / (key + ".json")).exists()


def test_known_failure_marker_records_and_skips_doomed_primary(tmp_path, monkeypatch):
    """正常路径：原样档 3 次全败后写标记文件，重跑跳过原样档、从收紧档起步。"""
    first: list[int | None] = []

    def fake_urlopen(request, timeout):
        cap = _cap_of(request)
        first.append(cap)
        if cap in (None, 610):
            return io.BytesIO(json.dumps(_malformed()).encode())
        return io.BytesIO(json.dumps(_ok(f"cap{cap}")).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    _, first_output = _run(tmp_path)
    assert first_output[FALLBACK_KEY] == "max_length_400"
    assert first == [None, None, None, 610, 400]
    marker = json.loads((tmp_path / generation_cache.KNOWN_FAILURES).read_text("utf8"))
    assert len(marker) == 1
    assert next(iter(marker.values()))["label"] == "primary"
    second: list[int | None] = []
    monkeypatch.setattr(
        generation_cache,
        "urlopen",
        lambda request, timeout: second.append(_cap_of(request))
        or io.BytesIO(json.dumps(_malformed()).encode()),
    )
    _, output = _run(tmp_path)
    assert second == [610]
    assert output[FALLBACK_KEY] == "max_length_400"


def test_known_failure_marker_skips_attempts_without_any_fallback(tmp_path, monkeypatch):
    """边界：无可收紧档时标记命中直接报错，不再重发注定失败的原样请求。"""
    calls: list[int] = []

    def fake_urlopen(request, timeout):
        calls.append(1)
        return io.BytesIO(json.dumps(_malformed()).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    with pytest.raises(DMSAError) as excinfo:
        _run(tmp_path, schema=NO_REPLACEMENT)
    assert calls == [1] * generation_cache.ATTEMPTS
    with pytest.raises(DMSAError) as excinfo:
        _run(tmp_path, schema=NO_REPLACEMENT)
    assert calls == [1] * generation_cache.ATTEMPTS
    assert "fallback ladder" not in str(excinfo.value)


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


def test_network_timeouts_are_retried_and_do_not_poison_the_marker(tmp_path, monkeypatch):
    """异常路径：请求超时属瞬时失败，可重试成功，且不写已知失败标记。"""
    calls: list[int] = []

    def fake_urlopen(request, timeout):
        calls.append(timeout)
        if len(calls) < 3:
            raise TimeoutError("timed out")
        return io.BytesIO(json.dumps(_ok()).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    _, output = _run(tmp_path)
    assert output["prompt_eval_count"] == 7
    assert calls == [generation_cache.ATTEMPT_TIMEOUT] * 3
    assert not (tmp_path / generation_cache.KNOWN_FAILURES).exists()


def test_unreachable_endpoint_raises_without_recording_a_known_failure(tmp_path, monkeypatch):
    """异常路径：全部请求不可达时报错，不把瞬时网络故障记成主路径已知失败。"""
    calls: list[int] = []

    def fake_urlopen(request, timeout):
        calls.append(1)
        raise OSError("connection refused")

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    with pytest.raises(DMSAError) as excinfo:
        _run(tmp_path, schema=NO_REPLACEMENT)
    assert "unreachable" in str(excinfo.value)
    assert len(calls) == generation_cache.ATTEMPTS
    assert not (tmp_path / generation_cache.KNOWN_FAILURES).exists()
    with pytest.raises(DMSAError):
        _run(tmp_path, schema=NO_REPLACEMENT)
    assert len(calls) == 2 * generation_cache.ATTEMPTS


def test_mixed_network_and_missing_usage_never_marks_the_primary(tmp_path, monkeypatch):
    """边界：网络失败与缺 usage 混合时结论不确定，收紧档可用但不写标记。"""
    first: list[str] = []

    def fake_urlopen(request, timeout):
        first.append("net")
        if len(first) < 3:
            raise TimeoutError("timed out")
        cap = _cap_of(request)
        if cap is None:
            first.append("bad")
            return io.BytesIO(json.dumps(_malformed()).encode())
        return io.BytesIO(json.dumps(_ok(f"cap{cap}")).encode())

    monkeypatch.setattr(generation_cache, "urlopen", fake_urlopen)
    _, output = _run(tmp_path)
    assert output[FALLBACK_KEY] == "max_length_610"
    assert not (tmp_path / generation_cache.KNOWN_FAILURES).exists()
