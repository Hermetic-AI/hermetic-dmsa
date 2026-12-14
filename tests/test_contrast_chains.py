"""revert / 二次修复链挖掘的测试."""

from __future__ import annotations

from benchmarks.coding.contrast_chains import (
    Chain,
    Commit,
    checks_in_source,
    find_chains,
    is_revert,
    select_checks,
)


def _files(mapping: dict[str, tuple[str, ...]]):
    return mapping.get


def test_is_revert_recognizes_subject_and_body():
    assert is_revert(Commit("a", 'Revert "Remove pairwise()"'))
    assert is_revert(Commit("b", "Revert PR 1194 changes to tail"))
    assert is_revert(Commit("c", "Merge pull request", "This reverts commit deadbee."))
    assert not is_revert(Commit("d", "Add threading.  Revert c6b640"))
    assert not is_revert(Commit("e", "fix: restore pairwise"))


def test_original_resolution_prefers_body_marker_then_quoted_subject():
    commits = [
        Commit("orig", "Remove pairwise()", ""),
        Commit("rev", 'Revert "Remove pairwise()"', "This reverts commit deadbee1."),
        Commit("q", 'Revert "Remove pairwise()"', ""),
        Commit("none", "Revert PR 7 tail", ""),
    ]
    chains = find_chains(
        "demo",
        commits,
        _files(
            {
                "orig": ("tests/test_recipes.py",),
                "rev": ("tests/test_recipes.py",),
                "deadbee1": ("tests/test_recipes.py",),
                "q": ("tests/test_recipes.py",),
                "none": ("tests/test_recipes.py",),
            }
        ),
    )
    by_revert = {chain.revert_sha: chain for chain in chains}
    assert by_revert["rev"].original_sha == "deadbee1"
    assert by_revert["q"].original_sha == "orig"
    assert "none" not in by_revert


def test_find_chains_appends_refixes_and_skips_merges():
    commits = [
        Commit("orig", "Remove pairwise()"),
        Commit("rev", 'Revert "Remove pairwise()"', "This reverts commit orig."),
        Commit("m", "Merge pull request #1"),
        Commit("fix", "Restore pairwise"),
        Commit("late", "docs: touch tests later"),
    ]
    chains = find_chains(
        "demo",
        commits,
        _files(
            {
                "orig": ("tests/test_recipes.py", "more_itertools/recipes.py"),
                "rev": ("tests/test_recipes.py",),
                "m": ("tests/test_recipes.py",),
                "fix": ("tests/test_recipes.py",),
                "late": ("tests/test_recipes.py",),
            }
        ),
    )
    assert len(chains) == 1
    assert chains[0].shas == ("orig", "rev", "fix", "late")
    assert chains[0].test_files == ("tests/test_recipes.py",)


def test_find_chains_caps_refixes_and_drops_unusable():
    commits = [Commit("orig", "A"), Commit("rev", 'Revert "A"', "This reverts commit orig.")]
    commits += [Commit(f"f{i}", f"fix {i}") for i in range(4)]
    files = {
        "orig": ("tests/test_a.py",),
        "rev": ("tests/test_a.py",),
        **{f"f{i}": ("tests/test_a.py",) for i in range(4)},
    }
    (chain,) = find_chains("demo", commits, _files(files))
    assert len(chain.shas) == 1 + 1 + 3
    alone = find_chains(
        "demo",
        [Commit("r", "Revert PR 1 tail")],
        _files({"r": ("tests/test_a.py",)}),
    )
    assert alone == []
    no_tests = find_chains(
        "demo",
        [Commit("o", "A"), Commit("r", 'Revert "A"', "This reverts commit o.")],
        _files({"o": ("src/a.py",), "r": ("src/a.py",)}),
    )
    assert no_tests == []


def test_checks_in_source_covers_async_classes_and_fallback():
    text = (
        "import x\n"
        "def test_top():\n    pass\n"
        "async def test_async():\n    pass\n"
        "class TestBox:\n    def test_method(self):\n        pass\n"
        "def helper():\n    pass\n"
    )
    assert checks_in_source(text) == (
        "TestBox::test_method",
        "test_async",
        "test_top",
    )
    broken = "def test_x(:\n  ??\n"
    assert checks_in_source(broken) == ("test_x",)


def test_select_checks_requires_presence_in_two_shas():
    chain_shas = ("s1", "s2", "s3")
    blobs = {
        ("s1", "tests/test_a.py"): "def test_keep():\n    pass\n"
        "def test_gone():\n    pass\n",
        ("s2", "tests/test_a.py"): "def test_keep():\n    pass\n",
        ("s3", "tests/test_a.py"): None,
    }
    chain = Chain("demo", "s2", "s1", chain_shas, ("tests/test_a.py",))
    assert select_checks(chain, lambda sha, path: blobs.get((sha, path))) == (
        "tests/test_a.py::test_keep",
    )
