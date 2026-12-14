"""锚点符号抽取的 AST 默认路径与正则兜底行为。"""

from dmsa.memory.coding.code_anchors import (
    KIND_DEFINES,
    _ast_qualified_symbols,
    _class_qualified_symbols,
    extract_anchors,
)

NESTED = """\
class Outer:
    def method(self):
        def inner():
            return 1
        return inner

async def top():
    return 0
"""


def test_ast_extracts_full_qualified_chain():
    ast_symbols = _ast_qualified_symbols(NESTED)
    assert ast_symbols is not None
    assert set(ast_symbols) == {
        ("Outer", "Outer"),
        ("Outer.method", "method"),
        ("Outer.method.inner", "inner"),
        ("top", "top"),
    }
    # 正则只把 class 算上级, 嵌套函数丢中间层; AST 默认路径补全该链.
    assert ("Outer.inner", "inner") in set(_class_qualified_symbols(NESTED))
    defines = {
        anchor.symbol for anchor in extract_anchors(NESTED) if anchor.kind == KIND_DEFINES
    }
    assert {"Outer", "Outer.method", "Outer.method.inner", "method", "inner", "top"} <= defines


def test_ast_ignores_comment_and_string_false_definitions():
    text = 'doc = """\ndef ghost():\n    pass\n"""\ndef real():\n    return 1\n'
    ast_symbols = _ast_qualified_symbols(text)
    assert ast_symbols is not None
    assert {name for _, name in ast_symbols} == {"real"}
    regex_symbols = _class_qualified_symbols(text)
    assert {name for _, name in regex_symbols} == {"ghost", "real"}


def test_falls_back_to_regex_when_code_not_parseable():
    assert _ast_qualified_symbols("def broken(:\n") is None
    anchors = extract_anchors("def broken(:\n")
    assert any(anchor.symbol == "broken" and anchor.kind == KIND_DEFINES for anchor in anchors)
