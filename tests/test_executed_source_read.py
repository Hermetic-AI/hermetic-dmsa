"""覆盖真实 pytest 重放、调用边和执行行定位的退回条件。"""

from types import SimpleNamespace

import pytest

from benchmarks.coding import test_execution_read as adapter
from dmsa.memory import SourceRead, SourceReader


@pytest.fixture
def project(tmp_path):
    pkg = tmp_path / "pkg"
    suite = tmp_path / "tests"
    pkg.mkdir()
    suite.mkdir()
    (pkg / "__init__.py").write_text(
        "from .leaf import opaque\n\ndef sender():\n    return opaque()\n", encoding="utf8"
    )
    (pkg / "leaf.py").write_text(
        "def opaque():\n    return 7\n\ndef setup_only():\n    return 5\n", encoding="utf8"
    )
    (suite / "test_api.py").write_text(
        "import pytest\nfrom pkg import sender\nfrom pkg.leaf import setup_only\n\n"
        "@pytest.fixture\ndef ready():\n    return setup_only()\n\n"
        "def test_call(ready):\n    assert sender() == 7\n\n"
        "def test_bad():\n    assert sender() == -1\n\n"
        "@pytest.mark.skip\ndef test_skip():\n    sender()\n",
        encoding="utf8",
    )
    return tmp_path


def test_probe_uses_exact_node_excludes_setup_and_tests(project):
    files = adapter.package_files(project, "pkg")
    status, hits, edges = adapter.probe(project, "tests/test_api.py::test_call", files)
    assert status == "observed"
    assert hits == {"pkg/__init__.py": [4], "pkg/leaf.py": [2]}
    assert edges == [["pkg/__init__.py", 4, "pkg/leaf.py", "opaque"]]


def test_family_requires_every_parameter_to_pass_all_phases(project):
    test = project / "tests/test_family.py"
    body = (
        "import pytest\nfrom pkg import sender\n"
        "@pytest.mark.parametrize('v',[0,1])\ndef test_api(v):\n"
        "    assert sender() == 7\n"
    )
    test.write_text(body, encoding="utf8")
    files = adapter.package_files(project, "pkg")
    node = "tests/test_family.py::test_api"
    state, runs = adapter.probe_family(project, node, files)
    assert state == "observed"
    assert set(runs) == {node + "[0]", node + "[1]"}
    assert adapter.probe_family(project, node, {**files, "pkg/leaf.py": "changed"}) == (
        "changed_source",
        {},
    )
    test.write_text(body + "    if v: pytest.skip('unsupported')\n", encoding="utf8")
    assert adapter.probe_family(project, node, files) == ("no_passing_family", {})


@pytest.mark.parametrize("node", ["test_bad", "test_absent", "test_skip"])
def test_nonpassing_or_missing_node_cannot_supply_code(project, node):
    _, hits, edges = adapter.probe(
        project, f"tests/test_api.py::{node}", adapter.package_files(project, "pkg")
    )
    assert hits == {}
    assert edges == []


def test_visible_call_bridges_to_an_unseen_helper_even_without_shared_terms(project, monkeypatch):
    src = "pkg/__init__.py"
    monkeypatch.setattr(
        adapter, "excerpts", lambda *args: {src: "3|def sender():\n4|    return opaque()"}
    )
    tok = SimpleNamespace(encode=lambda text: SimpleNamespace(ids=list(text)))
    test = SourceRead(
        "tests/test_api.py",
        9,
        ("def test_call(ready):", "    assert sender() == 7"),
        "history_symbol",
        "test_call",
    )
    header = (
        "[history-chain]\nhistorical_test=src-tree/tests/test_api.py::test_call PASSED @" + "a" * 64
    )
    reads, audit = adapter.traced_reads(project, "pkg", "sender", header, [test, None], tok)
    assert audit["route"] == "visible_call_to_unseen_callee"
    assert audit["caller_sites"] == [("pkg/__init__.py", 4)]
    assert reads[0] == test
    assert reads[1].text == "pkg/leaf.py\n1|def opaque():\n2|    return 7"
    assert len("\n".join(r.text for r in reads)) <= 256
    monkeypatch.setattr(adapter, "excerpts", lambda *args: {src: "3|def sender():"})
    fallback, audit = adapter.traced_reads(project, "pkg", "unrelated", header, [test, None], tok)
    assert fallback == [test, None]
    assert audit["status"] == "no_new_matching_line"


def test_restricts_anchors_and_context_to_observed_scope():
    reader = SourceReader(
        {"p.py": "def size(x):\n    return len(x)\ndef hidden():\n    return len('wrong')"}
    )
    args = {"executed_lines": {"p.py": {2}}, "token_count": len}
    result = reader.read("len", "", {}, **args)
    assert result == SourceRead(
        "p.py", 1, ("def size(x):", "    return len(x)"), "executed_line", "size"
    )
    assert reader.read("len", "", {"p.py": {2}}, **args) is None
    assert (
        reader.read("len", "", {}, target=("p.py", "hidden"), prefer_complete=True, **args) is None
    )
    assert reader.read("len", "", {}, token_count=len, executed_lines={"other.py": {2}}) is None
    assert reader.read("len", "", {}, token_count=len, executed_lines={}) is None


def test_rejects_out_of_scope_and_ambiguous_evidence(project):
    node = "tests/test_api.py::test_call"
    row = "historical_test=" + node + " PASSED @" + "b" * 64
    prefix = "[history-chain]\n"
    assert adapter.pointer(project, prefix + row) == (node, "b" * 64)
    for text in (
        "[request=test]\n" + row,
        prefix + row + "\n" + row,
        prefix + row.replace("tests/", "../tests/"),
    ):
        assert adapter.pointer(project, text) is None
