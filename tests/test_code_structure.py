"""code_structure 单元测试：调用图、数据流、跨文件依赖与结构关系落库。"""

from __future__ import annotations

import sqlite3

from dmsa.memory.coding.anchor_store import insert_structure
from dmsa.memory.coding.code_structure import (
    KIND_CALLS,
    KIND_FLOWS,
    KIND_IMPORTS,
    StructureEdge,
    extract_structure,
)

SOURCE = """\
import os.path
from .sibling import helper

CACHE = {}

class Repo:
    def load(self, key):
        return self.cache.get(key)

    def build(self, name):
        raw = CACHE[name]
        return raw.strip()

def top(x):
    y = helper(x)
    return y
"""


def test_call_edges_attribute_and_scope() -> None:
    edges = extract_structure(SOURCE)
    calls = {(e.source, e.target) for e in edges if e.kind == KIND_CALLS}
    assert ("Repo.load", "cache.get") in calls
    assert ("top", "helper") in calls
    assert ("Repo.build", "raw.strip") in calls
    assert not any(source == "" and target == "cache.get" for source, target in calls)


def test_flow_edges_trace_local_assignment() -> None:
    edges = extract_structure(SOURCE)
    flows = {(e.source, e.target) for e in edges if e.kind == KIND_FLOWS}
    assert ("top", "helper") in flows
    assert ("Repo.build", "CACHE") in flows
    assert ("Repo.load", "key") not in flows
    assert not any(target == "len" for _s, target in flows)


def test_import_edges_keep_relative_prefix() -> None:
    edges = extract_structure(SOURCE)
    imports = {(e.source, e.target) for e in edges if e.kind == KIND_IMPORTS}
    assert ("", "os.path") in imports
    assert ("", ".sibling") in imports


def test_nested_function_scope_is_separate() -> None:
    source = "def outer():\n    def inner():\n        return call_me()\n    return inner\n"
    edges = extract_structure(source)
    calls = {(e.source, e.target) for e in edges if e.kind == KIND_CALLS}
    assert ("outer.inner", "call_me") in calls
    assert ("outer", "call_me") not in calls


def test_unparseable_text_returns_empty() -> None:
    assert extract_structure("this is not python {{{") == ()
    assert extract_structure("") == ()


def test_edge_cap_and_dedupe() -> None:
    body = "\n".join(f"def f():\n    return g{i}()" for i in range(40))
    edges = extract_structure(body)
    assert len(edges) <= 32
    assert len(set(edges)) == len(edges)


def test_insert_structure_writes_relation_rows() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE code_relations(user_id, chunk_id, rel_type, target)")
    edges = (
        StructureEdge("top", KIND_CALLS, "helper"),
        StructureEdge("top", KIND_CALLS, "helper"),
        StructureEdge("", KIND_IMPORTS, "os.path"),
        StructureEdge("top", KIND_FLOWS, ""),
    )
    insert_structure(db, "u", "c1", edges)
    rows = sorted(db.execute("SELECT rel_type, target FROM code_relations"))
    assert rows == [("calls_symbol", "helper"), ("imports_module", "os.path")]


def test_fenced_code_block_yields_edges() -> None:
    text = (
        "调度器 wrapper 重试修复\n"
        "```python path=src/sched.py\n"
        "def wrapper():\n"
        "    return helper()\n"
        "```\n"
    )
    edges = extract_structure(text)
    calls = {(e.source, e.target) for e in edges if e.kind == KIND_CALLS}
    flows = {(e.source, e.target) for e in edges if e.kind == KIND_FLOWS}
    assert ("wrapper", "helper") in calls
    assert ("wrapper", "helper") in flows


def test_fenced_blocks_parse_independently() -> None:
    text = (
        "```python\n"
        "def good():\n"
        "    return helper()\n"
        "```\n"
        "中间的说明文字\n"
        "```text\n"
        "this is not python {{{\n"
        "```\n"
    )
    edges = extract_structure(text)
    calls = {(e.source, e.target) for e in edges if e.kind == KIND_CALLS}
    assert ("good", "helper") in calls


def test_fenced_blocks_merge_capped() -> None:
    blocks = "\n".join(
        f"```python\ndef f{i}():\n    return g{i}()\n```" for i in range(40)
    )
    edges = extract_structure(blocks)
    assert len(edges) <= 32
    assert len(set(edges)) == len(edges)


def test_diff_hunk_with_def_header_yields_edges() -> None:
    text = (
        "--- a/src/sched.py\n"
        "+++ b/src/sched.py\n"
        "@@ -10,6 +10,7 @@ def wrapper():\n"
        " def wrapper():\n"
        "-    return old_helper()\n"
        "+    return new_helper()\n"
        " \n"
    )
    edges = extract_structure(text)
    calls = {(e.source, e.target) for e in edges if e.kind == KIND_CALLS}
    assert ("wrapper", "new_helper") in calls
    assert not any(target == "old_helper" for _s, target in calls)


def test_mid_body_fragment_without_def_stays_empty() -> None:
    text = (
        "--- a/src/sched.py\n"
        "+++ b/src/sched.py\n"
        "@@ -20,3 +20,4 @@\n"
        "+    total = compute()\n"
        "+    return total\n"
    )
    assert extract_structure(text) == ()
