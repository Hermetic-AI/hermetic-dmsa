"""查询明确指定函数时才允许限定补丁范围。"""

from benchmarks.coding.query_scope import query_scope


def test_scope_requires_unique_exact_query_symbol():
    files = {"a.py": "def named_function():\n    return 1\n"}
    assert query_scope("Fix named_function", files) == ("a.py", "named_function")
    assert query_scope("Fix named_function_extra", files) is None
    assert query_scope("Fix ordinary behavior", files) is None


def test_scope_rejects_multiple_or_unshown_definitions():
    files = {
        "a.py": "def named_function():\n    return 1\n",
        "b.py": "def named_function():\n    return 2\n",
    }
    assert query_scope("Fix named_function", files) is None
    assert query_scope("Fix named_function", {"a.py": "def bad(:"}) is None
    assert (
        query_scope(
            "Fix named_function", {"a.py": "def named_function(): pass", "bad.py": "def bad(:"}
        )
        is None
    )
