"""SEARCH/REPLACE 解析器容错阶梯与救援档的回归测试（五类实测伪影）。"""

from __future__ import annotations

import json

import pytest

from benchmarks.coding.search_replace import SearchReplace
from dmsa.memory import CodingMemoryValidationError


def _editor() -> SearchReplace:
    files = {"p.py": "def a():\n    return 1\n\ndef b():\n    return 2\n"}
    sources = {"p.py": "3|\n4|def b():\n5|    return 2\n"}
    return SearchReplace(files, sources)


def test_expand_strips_echoed_row_number_prefixes() -> None:
    """正常路径：模型把「N|」行号前缀抄进块内容时，剥前缀后仍能唯一落位。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\n4|def b():\n5|    return 2\n=======\n4|def b():\n5|    return 3\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 4, "last": 5, "replacement": "def b():\n    return 3"}
    ]


def test_stripping_never_invents_a_match() -> None:
    """异常路径：剥前缀后仍不在展示面的搜索文本照旧拒绝。"""
    editor = _editor()
    with pytest.raises(CodingMemoryValidationError, match="not contiguous shown"):
        editor.expand("<<<<<<< SEARCH\n9|def c():\n=======\nz\n>>>>>>> REPLACE\n")


def test_prefix_only_search_block_is_empty_after_stripping() -> None:
    """边界：只剩行号前缀的搜索块剥完为空，按空块拒绝。"""
    editor = _editor()
    with pytest.raises(CodingMemoryValidationError, match="empty search block"):
        editor.expand("<<<<<<< SEARCH\n4|\n=======\nz\n>>>>>>> REPLACE\n")


def test_expand_strips_echoed_quote_escapes() -> None:
    """正常路径：模型按 JSON 习惯写 \\" 转义时，剥一层后仍能唯一落位且替换侧对称解码。"""
    files = {"p.py": 'def f():\n    """doc"""\n    return 1\n'}
    sources = {"p.py": '1|def f():\n2|    """doc"""\n3|    return 1\n'}
    editor = SearchReplace(files, sources)
    response = (
        "<<<<<<< SEARCH\ndef f():\n    \\\"\\\"\\\"doc\\\"\\\"\\\"\n"
        "=======\ndef f():\n    \\\"\\\"\\\"docs\\\"\\\"\\\"\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 1, "last": 2, "replacement": 'def f():\n    """docs"""'}
    ]


def test_raw_match_preserves_legitimate_backslash_quotes() -> None:
    """边界：源码本就含 \' 的行原样命中时不动替换内容，防容错误伤合法转义。"""
    files = {"p.py": "x = 'don\'t'\n"}
    sources = {"p.py": "1|x = 'don\'t'\n"}
    editor = SearchReplace(files, sources)
    response = "<<<<<<< SEARCH\nx = 'don\'t'\n=======\ny = 'can\'t'\n>>>>>>> REPLACE\n"
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 1, "last": 1, "replacement": "y = 'can\'t'"}
    ]


def test_replace_side_unescapes_even_when_search_matched_after_stripping() -> None:
    """正常路径：SEARCH 在剥前缀档命中、载荷仍带引号转义时，替换侧独立解码（行 1 回归）。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\n4|def b():\n5|    return 2\n"
        "=======\n4|def b():\n5|    return \\\"two\\\"\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 4, "last": 5, "replacement": 'def b():\n    return "two"'}
    ]


def test_replace_side_prefers_as_is_when_both_spellings_compile() -> None:
    """边界：原样载荷语法成立时不解码，保真模型写的合法转义。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\n4|def b():\n5|    return 2\n"
        "=======\n4|def b():\n5|    return 'can\\'t'\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 4, "last": 5, "replacement": "def b():\n    return 'can\\'t'"}
    ]


def test_replace_side_keeps_as_is_when_neither_spelling_compiles() -> None:
    """边界：两档都不成立时取原样，把语法错误留给落地校验报。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\n4|def b():\n5|    return 2\n"
        "=======\n4|def b():\n5|    return (\\\"\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {
            "file": "p.py",
            "first": 4,
            "last": 5,
            "replacement": "def b():\n    return (\\\"",
        }
    ]


def test_expand_strips_echoed_trailing_newline_escapes() -> None:
    """正常路径：模型把 JSON 转义换行写进每行行尾时剥掉后仍能唯一落位（humanize 行回归）。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\n    return 2\\n\n=======\n    return 3\\n\n>>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 5, "last": 5, "replacement": "    return 3"}
    ]


def test_replace_side_strips_trailing_newlines_when_search_matched_plain() -> None:
    """边界：SEARCH 原样命中而载荷行尾带字面量 \\n 时，替换侧独立剥除。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\ndef b():\n    return 2\n"
        "=======\ndef b():\n    return 3\\n\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 4, "last": 5, "replacement": "def b():\n    return 3"}
    ]


def test_replace_side_keeps_legitimate_inner_newline_escapes() -> None:
    """边界：字符串内部的合法 \\n 不在行尾，原样载荷语法成立时保持不动。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\n4|def b():\n5|    return 2\n"
        "=======\n4|def b():\n5|    print(\"a\\nb\")\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 4, "last": 5, "replacement": 'def b():\n    print("a\\nb")'}
    ]


def test_paraphrased_context_is_trimmed_to_the_exact_core() -> None:
    """正常路径：上下文被模型复述失真时剪掉，只留精确命中的核心改行（humanize 回归）。"""
    files = {"p.py": "def a():\n    value = int(value)\n    return value\n"}
    sources = {"p.py": "2|    value = int(value)\n3|    return value\n"}
    editor = SearchReplace(files, sources)
    response = (
        "<<<<<<< SEARCH\n    if not math.isfinite(float(value)):\n"
        "        return _format_not_finite(float(value))\n    value = int(value)\n"
        "=======\n    if not math.isfinite(float(value)):\n"
        "        return _format_not_finite(float(value))\n    value = int(round(float(value)))\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {
            "file": "p.py",
            "first": 2,
            "last": 2,
            "replacement": "    value = int(round(float(value)))",
        }
    ]


def test_trimmed_context_must_be_identical_on_both_sides() -> None:
    """异常路径：两侧不一致的未命中行含编辑意图，不能剪掉，照旧拒绝。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\n    nosuch()\n    return 2\n=======\n    nosuch2()\n    return 3\n"
        ">>>>>>> REPLACE\n"
    )
    with pytest.raises(CodingMemoryValidationError, match="not contiguous shown"):
        editor.expand(response)


def test_ambiguous_core_line_is_rejected_not_shrunk() -> None:
    """异常路径：核心行在展示面多处落位时拒绝，不许缩到更短的巧合匹配。"""
    files = {"p.py": "x = 1\nx = 1\nx = 1\n"}
    sources = {"p.py": "1|x = 1\n2|x = 1\n3|x = 1\n"}
    editor = SearchReplace(files, sources)
    response = (
        "<<<<<<< SEARCH\n    ctx()\nx = 1\n=======\n    ctx()\nx = 2\n>>>>>>> REPLACE\n"
    )
    with pytest.raises(CodingMemoryValidationError):
        editor.expand(response)


def test_multi_line_core_keeps_all_changed_lines() -> None:
    """边界：核心含多个连续改行时整体命中并全部进入替换。"""
    files = {"p.py": "def a():\n    x = 1\n    y = 2\n    return x\n"}
    sources = {"p.py": "2|    x = 1\n3|    y = 2\n4|    return x\n"}
    editor = SearchReplace(files, sources)
    response = (
        "<<<<<<< SEARCH\n    bogus()\n    x = 1\n    y = 2\n"
        "=======\n    bogus()\n    x = 3\n    y = 4\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 2, "last": 3, "replacement": "    x = 3\n    y = 4"}
    ]


def test_constant_indent_shift_is_reanchored() -> None:
    """正常路径：块整体缩进差恒定时命中，替换行按同平移量回锚（humanize 缩进回归）。"""
    files = {"p.py": "def a():\n        x = 1\n        return x\n"}
    sources = {"p.py": "2|        x = 1\n3|        return x\n"}
    editor = SearchReplace(files, sources)
    response = (
        "<<<<<<< SEARCH\n    x = 1\n    return x\n=======\n    x = 2\n    return x\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {
            "file": "p.py",
            "first": 2,
            "last": 3,
            "replacement": "        x = 2\n        return x",
        }
    ]


def test_non_constant_indent_shift_is_rejected() -> None:
    """异常路径：各行缩进平移量不一致时不命中，防止宽容匹配落错位。"""
    files = {"p.py": "def a():\n        x = 1\n    return x\n"}
    sources = {"p.py": "2|        x = 1\n3|    return x\n"}
    editor = SearchReplace(files, sources)
    response = (
        "<<<<<<< SEARCH\n    x = 1\n    return x\n=======\n    x = 2\n    return y\n"
        ">>>>>>> REPLACE\n"
    )
    with pytest.raises(CodingMemoryValidationError, match="not contiguous shown"):
        editor.expand(response)
