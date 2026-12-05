"""确保同一 pytest 类的不同方法和参数不会被当作同一个故障探针。"""

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.selector import discriminate


@pytest.mark.parametrize(
    ("other", "expected"),
    [
        ("test_price[east/west]", True),
        ("test_ttl[east/west]", False),
        ("test_price[east east]", False),
    ],
)
def test_opposite_results_need_full_pytest_identity(tmp_path, other, expected):
    prefix = "tests/test_cache.py::TestCache::"
    mem = CodingMemory(tmp_path / "checks.sqlite", policy=SearchPolicy(diagnostic_weight=1))
    try:
        for i, (node, state) in enumerate((("test_price[east/west]", "FAILED"), (other, "PASSED"))):
            mem.add(
                str(i),
                "u",
                str(i),
                [
                    SourceMessage("user", "stale cache bug"),
                    SourceMessage("tool", f"{prefix}{node} {state}"),
                    SourceMessage(
                        "assistant", f"\x60\x60\x60py path=cache.py\nreturn {i}\n\x60\x60\x60"
                    ),
                    SourceMessage("tool", "tests/test_cache.py::test_fix PASSED"),
                ],
            )
        seeds = {r["id"]: 0.1 for r in mem.store.rows("u") if r["role"] == "episode"}
        assert len(seeds) == 2
        notes = discriminate(mem.store, "u", "stale cache bug", seeds, SearchPolicy(), None)
        assert bool(notes) == expected
        if expected:
            assert all(prefix + other in text for text in notes.values())
    finally:
        mem.close()
