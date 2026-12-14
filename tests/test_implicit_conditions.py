"""隐式条件抽取的正常、异常与边界行为, 以及离线 rekey 的落库与回滚。"""

from __future__ import annotations

import json

import pytest

from dmsa.memory import CodingMemory, CodingMemoryValidationError, SourceMessage
from dmsa.memory.coding.implicit_conditions import (
    ImplicitConditionExtractor,
    event_conditions_with,
    merge_conditions,
    rekey_conditions,
)

_PATCH = "```python path=tests/test_cache.py\ndef test_load():\n    assert load_cache()\n```"
_PASSED = "验证：pytest tests/test_cache.py::test_load -q: 1 passed"
_TENANT = {"single": "单租户", "cross": "跨租户"}


def _reply(payload: object) -> ImplicitConditionExtractor:
    return ImplicitConditionExtractor(lambda _prompt: json.dumps(payload))


def _spoken(tenant: str, state: str) -> str:
    return f"{_TENANT[tenant]}价格{state}"


def _turn(tail: str) -> list[SourceMessage]:
    return [
        SourceMessage("user", "tests/test_cache.py 的 test_load 失败，需要修复缓存。"),
        SourceMessage("assistant", f"修复：\n{_PATCH}\n{_PASSED}{tail}"),
    ]


def _cond(mem: CodingMemory) -> list[str]:
    rows = mem.store.db.execute(
        "SELECT cond FROM episode_versions WHERE user_id='u' ORDER BY rowid"
    ).fetchall()
    return [str(row["cond"]) for row in rows]


def test_extract_normalizes_strips_and_sorts() -> None:
    """正常路径: 剥围栏与首尾空白后按键排序, 空映射返回空条件。"""
    fenced = '```json\n{"conditions": {"tenant": "single", "platform": " windows "}}\n```'
    assert ImplicitConditionExtractor(lambda _p: fenced).extract("x") == (
        ("platform", "windows"),
        ("tenant", "single"),
    )
    assert _reply({"conditions": {}}).extract("x") == ()
    assert _reply({}).extract("x") == ()


def test_extract_rejects_malformed_output() -> None:
    """异常路径: 非 JSON、形状不对、值非文本都拒绝, 不静默修正。"""
    for payload in (
        "not json",
        "[1]",
        {"notes": 1},
        {"conditions": [1]},
        {"conditions": {"platform": 5}},
    ):
        with pytest.raises(CodingMemoryValidationError):
            _reply(payload).extract("x")


def test_extract_tolerates_think_blocks_and_prose_wrap() -> None:
    """边界: 剥思考块、从说明文字里取首个 JSON 对象是确定性容错阶梯。"""
    thinking = '<think>分析中...</think>\n{"conditions": {"platform": "windows"}}'
    assert ImplicitConditionExtractor(lambda _p: thinking).extract("x") == (
        ("platform", "windows"),
    )
    wrapped = 'Here is the JSON:\n{"conditions": {"region": "eu"}}\nDone.'
    assert ImplicitConditionExtractor(lambda _p: wrapped).extract("x") == (("region", "eu"),)
    broken = 'reamble\n{"conditions": {"region": }\n'
    with pytest.raises(CodingMemoryValidationError, match="not valid JSON"):
        ImplicitConditionExtractor(lambda _p: broken).extract("x")


def test_extract_rejects_charset_and_overflow() -> None:
    """边界: 键/值字符集不合与超上限拒绝; 同键异值视为歧义回退无条件。"""
    with pytest.raises(CodingMemoryValidationError, match="invalid key or value"):
        _reply({"conditions": {"Platform": "windows"}}).extract("x")
    with pytest.raises(CodingMemoryValidationError, match="invalid key or value"):
        _reply({"conditions": {"tenant": "a,b"}}).extract("x")
    with pytest.raises(CodingMemoryValidationError, match="too many"):
        _reply({"conditions": {f"k{i}": "v" for i in range(5)}}).extract("x")
    ambiguous = {"conditions": {"platform": "windows", " platform": "macos"}}
    assert _reply(ambiguous).extract("x") == ()


def test_merge_priority_and_dedupe() -> None:
    """跨组融合: 同键同值去重, 同键异值先出现的组优先。"""
    explicit = (("tenant", "single"),)
    implicit = (("tenant", "cross"), ("platform", "windows"))
    assert merge_conditions(explicit, implicit) == (
        ("platform", "windows"),
        ("tenant", "single"),
    )
    assert merge_conditions(explicit, explicit) == explicit
    assert merge_conditions() == ()


def test_event_conditions_with_prefers_explicit() -> None:
    """融合: 显式观测键不被模型改写, 模型只补显式没有的键。"""
    extractor = _reply({"conditions": {"tenant": "cross", "platform": "windows"}})
    assert event_conditions_with(_spoken("single", "正确"), extractor) == (
        ("platform", "windows"),
        ("tenant", "single"),
    )
    assert event_conditions_with("无条件的验证消息", extractor) == (
        ("platform", "windows"),
        ("tenant", "cross"),
    )


def test_rekey_updates_and_is_idempotent(tmp_path) -> None:
    """正常路径: 隐式条件写进 cond; 再跑零改动; patch_key 过滤生效。"""
    mem = CodingMemory(tmp_path / "rekey.db")
    mem.add("r1", "u", "s", _turn("\n这个修复只在 Windows 上验证过"))
    assert _cond(mem) == [""]
    extractor = ImplicitConditionExtractor(
        lambda prompt: json.dumps(
            {"conditions": {"platform": "windows"} if "Windows" in prompt else {}}
        )
    )
    assert rekey_conditions(mem.store.db, "u", extractor) == 1
    assert _cond(mem) == ["platform=windows"]
    assert rekey_conditions(mem.store.db, "u", extractor) == 0
    assert rekey_conditions(mem.store.db, "u", extractor, patch_key="no-such-key") == 0
    mem.close()


def test_rekey_keeps_explicit_on_model_conflict(tmp_path) -> None:
    """边界: 模型与显式条件冲突时显式优先, 确定性键不被改写。"""
    mem = CodingMemory(tmp_path / "rekey.db")
    mem.add("r1", "u", "s", _turn(f"\n{_spoken('single', '正确')}"))
    assert _cond(mem) == ["tenant=single"]
    extractor = _reply({"conditions": {"tenant": "cross", "platform": "windows"}})
    assert rekey_conditions(mem.store.db, "u", extractor) == 1
    assert _cond(mem) == ["platform=windows,tenant=single"]
    mem.close()


def test_rekey_rolls_back_on_extraction_failure(tmp_path) -> None:
    """异常路径: 任一条抽取失败整体回滚, 不留半套条件键。"""
    mem = CodingMemory(tmp_path / "rekey.db")
    mem.add("r1", "u", "s", _turn("\n这个修复只在 Windows 上验证过"))
    mem.add("r2", "u", "s", _turn("\n这个修复只在 macOS 上验证过"))
    calls = {"n": 0}

    def complete(_prompt: str) -> str:
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("model down")
        return json.dumps({"conditions": {"platform": "windows"}})

    extractor = ImplicitConditionExtractor(complete)
    with pytest.raises(CodingMemoryValidationError, match="completion failed"):
        rekey_conditions(mem.store.db, "u", extractor)
    assert _cond(mem) == ["", ""]
    mem.close()
