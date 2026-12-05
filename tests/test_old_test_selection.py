"""旧测试选择仅使用任务标题和父版本测试。"""

from benchmarks.coding.old_test_selection import choose_parent_tests


def test_old_tests_are_ranked_by_query_and_failed_nodes_skipped(tmp_path, monkeypatch):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_generic.py").write_text(
        "def test_nested_generic(): pass\ndef test_unrelated(): pass\n", encoding="utf8"
    )
    (tests / "test_nested.py").write_text(
        "def test_nested_roundtrip(): pass\ndef test_broken_generic(): pass\n", encoding="utf8"
    )
    called = []

    def fake(repo, revision, root, nodes):
        called.append(nodes[0])
        return (1 if "broken" in nodes[0] else 0, "")

    monkeypatch.setattr("benchmarks.coding.old_test_selection.independent_tests", fake)
    result = choose_parent_tests(tmp_path, "parent", tmp_path, "Fix nested generic structures")
    assert "tests/test_nested.py::test_nested_roundtrip" in result
    assert "tests/test_generic.py::test_nested_generic" in result
    assert all("broken" not in n for n in result)
    assert len(called) <= 12


def test_no_matching_old_tests_means_no_coverage(tmp_path):
    assert choose_parent_tests(tmp_path, "rev", tmp_path, "Fix namedtuple") == []
