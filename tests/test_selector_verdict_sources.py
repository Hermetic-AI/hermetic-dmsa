"""判别侧判定来源扩展：0 failed 归一化、退出码、断言展开、参数化 nodeid。"""

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.kernel.selector import CHECK, discriminate


def test_zero_failed_normalization_and_mixed_signals():
    assert line_verdict("tests/test_cache.py::test_a 1 passed, 0 failed") == "PASSED"
    assert line_verdict("tests/test_cache.py::test_a 0 errors, 0 failed") is None
    assert line_verdict("tests/test_cache.py::test_a 1 passed, 2 failed") == "FAILED"
    assert line_verdict("tests/test_cache.py::test_a 0 passed, 0 failed") is None
    assert line_verdict("tests/test_cache.py::test_a didn't pass") == "FAILED"


def test_exit_code_and_assertion_mismatch_are_verdicts():
    assert line_verdict("tests/test_cache.py::test_a exit code 1") == "FAILED"
    assert line_verdict("tests/test_cache.py::test_a exited with code 0") == "PASSED"
    assert line_verdict("tests/test_cache.py::test_a expected=1 actual=2") == "FAILED"
    assert line_verdict("exit code 2 without a check") == "FAILED"
    assert line_verdict("no verdict here") is None


def test_matching_observation_pair_is_a_passing_observation():
    """actual 与 expected 成对且相等的机器观测行是通过观测, 不按断言展开判失败."""
    assert line_verdict("metric=load actual=1 expected=1 module=cache") == "PASSED"
    assert line_verdict("tests/test_cache.py::test_a expected=1 actual=1") == "PASSED"
    assert line_verdict("tests/test_cache.py::test_a exit code 0 expected=1 actual=1") == "PASSED"
    # 不等仍是失败; 只带 actual 的断言展开行维持失败
    assert line_verdict("metric=load actual=0 expected=1 module=session") == "FAILED"
    assert line_verdict("AssertionError: actual=5") == "FAILED"


def test_other_failure_signals_win_over_matching_pair():
    """边界条件: 行内另有失败信号或非零退出码时, 成对相等不能把它洗成通过."""
    assert line_verdict("tests/test_cache.py::test_a 2 failed expected=1 actual=1") == "FAILED"
    assert line_verdict("tests/test_cache.py::test_a didn't pass expected=1 actual=1") == "FAILED"
    assert line_verdict("tests/test_cache.py::test_a exit code 1 expected=1 actual=1") == "FAILED"
    assert line_verdict("tests/test_cache.py::test_a 0 passed expected=1 actual=1") == "PASSED"


def test_quoted_parametrized_nodeid_is_anchored():
    assert CHECK.findall("run 'tests/test_cache.py::test_a[tenant-1]' PASSED") == [
        "tests/test_cache.py::test_a[tenant-1]"
    ]
    assert CHECK.findall("(tests/test_cache.py::test_a[\"q\"]) FAILED") == [
        'tests/test_cache.py::test_a["q"]'
    ]


def test_discriminate_accepts_new_verdict_sources(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(neighbor_window=0))
    fixtures = (
        ("tests/test_cache.py::test_tenant FAILED", "return tenant"),
        ("tests/test_cache.py::test_tenant exit code 0", "return now"),
    )
    for i, (verdict, fix) in enumerate(fixtures):
        mem.add(
            str(i),
            "u",
            str(i),
            [
                SourceMessage("user", f"stale cache failure {i}"),
                SourceMessage("tool", verdict),
                SourceMessage(
                    "assistant",
                    f"\x60\x60\x60python path=cache.py\ndef key():\n    {fix}\n\x60\x60\x60",
                ),
                SourceMessage("tool", "tests/test_cache.py::test_other 1 passed, 0 failed"),
            ],
        )
    rows = mem.store.rows("u")
    seeds = {r["id"]: 0.1 for r in rows if r["role"] == "episode"}
    assert len(seeds) == 2
    scores = dict(seeds)
    notes = discriminate(mem.store, "u", "stale cache bug", scores, SearchPolicy(), None)
    assert notes
    promoted = {r["text"] for r in rows if scores.get(r["id"], 0) > 0.1}
    assert "tests/test_cache.py::test_tenant FAILED" in promoted
    assert "tests/test_cache.py::test_tenant exit code 0" in promoted
    mem.close()
