"""验证跨分支补读的别名、互斥关系、来源与总预算。"""

from dmsa.memory import read_dispatch_branches

CODE = """class Editor:
    def write(self, left, right, fallback):
        record = self.store
        if left is None:
            record(fallback)
        elif right is None:
            record(left)
        else:
            record(right)
        record(left)
    def store(self, value):
        return value
"""
REV = "f" * 40
PREFIX = f"[history-chain]\nhistorical_dispatch=app.py:2 @{'a' * 64} rev={REV}\n"
PREFIX += "observed_target=basic.py::Basic.write line=3 [plain] return None\n"
PREFIX += "observed_target=alt.py::Editor.write line=3 [order] record = self.store\n"
PREFIX += "observed_helper=alt.py::Editor.store line=12 via=Editor.write:5 [order] return value\n"
FILES = {
    "basic.py": "class Basic:\n    def write(self):\n        return None",
    "alt.py": CODE,
    "app.py": "def emit(obj):\n    return obj.write()",
}


def reads(code=CODE, prefix=PREFIX, budget=256):
    return read_dispatch_branches(
        prefix,
        REV,
        {**FILES, "alt.py": code},
        {"basic.py": {3}},
        token_count=len,
        max_tokens=budget,
    )


def test_only_siblings_with_changed_arguments_are_returned_as_inferred_source():
    result = reads()
    assert [r.first for r in result] == [7, 9]
    assert all(r.reason == "alternate_callsite" and r.symbol == "Editor.write" for r in result)
    assert len("\n".join(r.text for r in result)) <= 256
    assert len(reads(budget=55)) <= 1
    assert reads(budget=1) == ()
    same = CODE.replace("record(right)", "record(fallback)")
    assert [r.first for r in reads(same)] == [7]


def test_no_branch_inference_on_rebind_missing_source_or_wrong_callsite():
    for text in (
        CODE.replace(
            "        record(left)\n    def store", "        record = unknown\n    def store"
        ),
        CODE.replace("record = self.store", "record = self.other"),
        CODE.replace("record(fallback)", "record(fallback); record(left)"),
    ):
        assert not reads(text)
    assert not reads(
        prefix=PREFIX.replace("Editor.write:5", "Editor.write:7").replace(
            "[order]", "[different]", 1
        )
    )
    assert not reads(prefix=PREFIX.replace("return value", "stale"))
    assert not reads(prefix="[history-chain]\n[request=opaque]" + PREFIX)
