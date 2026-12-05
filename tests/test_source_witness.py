"""补齐静态调用和旧测试时，报告必须能回到工具原文。"""

import json

import pytest

from benchmarks.coding.chain_http import _http
from dmsa.memory import AsOf, CodingMemory, SearchPolicy, SourceMessage, snapshot_witnesses
from dmsa.memory.adapters.source_witness import PREFIX, parse_witness
from dmsa.memory.kernel.historical_test import historical_test

REV = "a" * 40
FILES = {
    "p/entry.py": "from .impl import price as lookup\ndef total():\n    return lookup()",
    "p/impl.py": "def price(): return 3",
}


def test_snapshot_quotes_round_trip_and_are_cited_in_http(tmp_path):
    (receipt,) = snapshot_witnesses(REV, FILES)
    edge = parse_witness(receipt)
    assert edge.call_line == 3
    assert edge.target_line == 1
    assert json.loads(receipt[len(PREFIX) :])[-2] == [3, "lookup()"]
    turns = [
        {
            "request_id": "old",
            "session_id": "old",
            "messages": [{"role": "tool", "content": receipt}],
        }
    ]
    raw, _, _ = _http(turns, {"repo": "p", "query": "total calculation"}, 2, tmp_path)
    head = raw.partition("[request=")[0]
    assert "entry=p/entry.py::total @" in head
    assert "implementation=p/impl.py::price @" in head
    assert "patch_check=missing" in head
    assert "static_source=" + REV in head


@pytest.mark.parametrize(
    "extra",
    ["if ready:\n    from .other import price as lookup", "lookup = other", "from .other import *"],
)
def test_snapshot_abstains_when_import_is_rebound(extra):
    assert not snapshot_witnesses(REV, {**FILES, "p/entry.py": FILES["p/entry.py"] + "\n" + extra})


def test_snapshot_refuses_missing_or_rebound_target():
    assert not snapshot_witnesses(REV, {"p/entry.py": FILES["p/entry.py"]})
    assert not snapshot_witnesses(
        REV, {**FILES, "p/impl.py": FILES["p/impl.py"] + "\nprice = other"}
    )
    assert not snapshot_witnesses("main", FILES)


def test_wrong_call_or_partial_or_unsafe_path_has_no_edge():
    (receipt,) = snapshot_witnesses(REV, FILES)
    assert parse_witness(receipt[:-2]) is None
    assert parse_witness(receipt.replace("lookup()", "unknown()")) is None
    assert parse_witness(receipt.replace("p/impl.py", "../p/impl.py")) is None


def test_as_of_and_role_apply_before_static_lookup(tmp_path):
    (receipt,) = snapshot_witnesses(REV, FILES)
    mem = CodingMemory(tmp_path / "s", policy=SearchPolicy(history_chain=2))
    try:
        mem.add("first", "u", "s", [SourceMessage("assistant", receipt)])
        mem.add("second", "u", "s2", [SourceMessage("tool", receipt)])
        assert not any(
            "static_source=" in h.content
            for h in mem.search_as_of("total", "u", 5, AsOf(revision=1)).hits
        )
        assert not mem.search("total", "other", 5)
        assert any("static_source=" in h.content for h in mem.search("total", "u", 5))
    finally:
        mem.close()


def test_historical_green_test_is_independent_of_patch(tmp_path):
    log = f"[historical-pytest rev={REV}]\ntests/test_price.py::test_rounding PASSED"
    turns = [{"request_id": "r", "session_id": "s", "messages": [{"role": "tool", "content": log}]}]
    raw, _, _ = _http(turns, {"repo": "p", "query": "fix rounding"}, 2, tmp_path)
    head = raw.partition("[request=")[0]
    assert "patch_check=missing" in head
    assert "historical_test=tests/test_price.py::test_rounding PASSED @" in head
    for invalid in (
        log.replace("PASSED", "FAILED"),
        log.replace("tests/", "../"),
        log + "\nFAILED",
    ):
        assert not historical_test([("c", 1.0, {"role": "tool", "text": invalid})], "rounding")
    assert not historical_test([("c", 1.0, {"role": "user", "text": log})], "rounding")
    assert not historical_test([("c", 1.0, {"role": "tool", "text": log})], "unrelated crash")


def test_inherited_pytest_location_returns_readonly_definition(tmp_path):
    from types import SimpleNamespace

    from benchmarks.coding.chain_read import targeted

    folder = tmp_path / "tests"
    folder.mkdir()
    (folder / "__init__.py").write_text(
        "class Shared:\n    def test_price(self): assert True\n", encoding="utf8"
    )
    node = "tests/test_price.py::Derived::test_price"
    body = (
        f"[historical-pytest rev={REV}]\n{node} PASSED"
        "\ndefinition=tests/__init__.py::Shared.test_price"
    )

    def search(text):
        return historical_test([("a" * 64, 1.0, {"role": "tool", "text": text})], "round price")

    prefix = "[history-chain]\nentry=missing\nimplementation=missing\npatch_check=missing\n"
    tok = SimpleNamespace(encode=lambda s: SimpleNamespace(ids=s.split()))
    reads, trace = targeted(tmp_path, "pkg", "round price", prefix + search(body), 2, tok)
    assert trace["test"] == "delivered"
    assert reads[0].path == "tests/__init__.py"
    assert reads[0].symbol == "Shared.test_price"
    assert not search(body.replace("Shared.test_price", "Shared.test_other"))
    assert not search(body.replace("tests/__init__.py", "tests/../pkg.py"))


def test_complete_test_preserves_local_fixture_without_crossing_into_sibling():
    from dmsa.memory import SourceReader

    lines = [
        "def test_size():",
        "    class Local:",
        "        size = 3",
        "    assert Local.size == 3",
    ]
    reader = SourceReader({"tests/test_x.py": "\n".join([*lines, "def test_other(): pass"])})

    def read(budget, shown):
        return reader.read(
            "size",
            "",
            shown,
            target=("tests/test_x.py", "test_size"),
            prefer_complete=True,
            token_count=len,
            max_tokens=budget,
        )

    assert read(500, {}).lines == tuple(lines)
    assert read(64, {}).lines != tuple(lines)
    assert read(500, {"tests/test_x.py": {2}}).lines != tuple(lines)
