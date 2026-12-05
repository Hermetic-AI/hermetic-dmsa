"""验证复制操作、接收类型和真实通过的历史测试必须来自同一记录。"""

from benchmarks.coding.chain_http import _http
from benchmarks.coding.public_solver import package_files
from benchmarks.coding.test_execution_read import probe
from dmsa.memory.kernel.historical_test import copy_subject, historical_test, requested_copy

REV = "a" * 40
QUERY = "Fix shallow copies of caches deep-copying subclass attributes"


def record(name, labels):
    return (
        f"[historical-pytest rev={REV}]\ntests/test_api.py::test_{name} PASSED\n"
        f"observed_operations={labels}"
    )


def test_competition_search_requires_matching_operation_and_type(tmp_path):
    def turn(key, labels):
        return {
            "request_id": key,
            "session_id": "s",
            "messages": [{"role": "tool", "content": record(key, labels)}],
        }

    decoy = turn(
        "subclass_shallow_copy", "deep:copy.deepcopy@pkg.Cache,shallow:copy.copy@builtins.function"
    )
    actual = turn("copy", "shallow:copy.copy@pkg.Cache")
    for i, turns in enumerate(([decoy], [decoy, actual])):
        directory = tmp_path / str(i)
        directory.mkdir()
        raw, _, _ = _http(turns, {"repo": "pkg", "query": QUERY}, 2, directory)
        head = raw.partition("[request=")[0]
        if i:
            assert "historical_test=tests/test_api.py::test_copy PASSED @" in head
            assert "historical_operation=shallow:copy.copy@pkg.Cache @" in head
            assert (
                head.split(" PASSED @")[1].splitlines()[0]
                == head.split("copy@pkg.Cache @")[1].splitlines()[0]
            )
        else:
            assert "historical_operation=missing" in head


def test_ambiguous_query_or_malformed_receipt_gets_no_verified_operation():
    assert requested_copy(QUERY) == "shallow:copy.copy"
    assert copy_subject(QUERY) == "cache"
    assert requested_copy("shallow copy vs deep copy") == ""
    assert requested_copy("do not shallow copy caches") == ""
    assert copy_subject("deep-copying timed caches") == "timedcache"
    for text in (
        record("copy", "shallow:copy.copy@../cache"),
        record("copy", "shallow:fake.copy"),
        record("copy", "shallow:copy.copy@p.Cache").replace("PASSED", "FAILED"),
    ):
        assert historical_test([("cid", 1.0, {"role": "tool", "text": text})], QUERY) == ""
    legacy = record("subclass", "").split("\nobserved_operations=")[0]
    assert "test_subclass PASSED" in historical_test(
        [("cid", 1.0, {"role": "tool", "text": legacy})], QUERY
    )


def test_profile_observes_alias_and_subclass_excludes_setup_nested_and_failed_runs(tmp_path):
    folder = tmp_path / "pkg"
    folder.mkdir()
    tests = tmp_path / "tests"
    tests.mkdir()
    (folder / "__init__.py").write_text(
        "from copy import deepcopy\nclass Cache:\n    def __copy__(self): return deepcopy(self)\n"
        "class Table(Cache):\n    def size(self): return 1\n",
        encoding="utf8",
    )
    (tests / "test_ops.py").write_text(
        "from copy import copy as duplicate, deepcopy\nimport pytest\nfrom pkg import Table\n"
        "@pytest.fixture\ndef ready():\n    return deepcopy([1])\n"
        "def test_good(ready):\n    assert duplicate(Table()).size() == 1\n"
        "def test_bad():\n    duplicate(Table())\n    assert False\n",
        encoding="utf8",
    )
    files = package_files(tmp_path, "pkg")
    labels = set()
    status, _, _ = probe(
        tmp_path, "tests/test_ops.py::test_good", files, observed_operations=labels
    )
    assert status == "observed"
    assert labels == {"shallow:copy.copy@pkg.Cache", "shallow:copy.copy@pkg.Table"}
    status, lines, _ = probe(
        tmp_path, "tests/test_ops.py::test_good", files, operation="shallow:copy.copy@pkg.Cache"
    )
    assert status == "observed"
    assert lines == {"pkg/__init__.py": [3]}
    labels = set()
    status, _, _ = probe(tmp_path, "tests/test_ops.py::test_bad", files, observed_operations=labels)
    assert status == "test_failed_or_missing"
    assert labels == set()
