"""同预算验证区别故障解释的原始检查、图扩展和缺证据时的回退。"""

from dataclasses import replace

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.selector import discriminate


def test_opposite_observations_have_priority_only_for_bug_queries(tmp_path):
    policy = SearchPolicy(neighbor_window=0)
    mem = CodingMemory(tmp_path / "db", policy=policy)
    for i, (failure, fix, check) in enumerate(
        (
            ("tests/test_cache.py::test_tenant FAILED", "return tenant, item", "test_tenant"),
            ("tests/test_cache.py::test_clock FAILED", "return now + ttl", "test_clock"),
        )
    ):
        msgs = [
            SourceMessage("user", f"stale cache failure {i}"),
            SourceMessage("tool", failure),
            SourceMessage(
                "assistant",
                f"\x60\x60\x60python path=cache.py\ndef key():\n    {fix}\n\x60\x60\x60",
            ),
            SourceMessage("tool", f"tests/test_cache.py::{check} PASSED"),
        ]
        # The TTL case had a passing isolation check before its own fix.
        if i:
            msgs.insert(1, SourceMessage("tool", "tests/test_cache.py::test_tenant PASSED"))
        mem.add(str(i), "u", str(i), msgs)
    rows = mem.store.rows("u")
    seeds = {r["id"]: 0.1 for r in rows if r["role"] == "episode"}
    assert len(seeds) == 2
    # Record a contrasting failing diagnostic in the TTL session as an observed failure field.
    # The same test must have opposite results in distinct patch groups.
    mem.add(
        "3",
        "u",
        "third",
        [
            SourceMessage("user", "cache stale again"),
            SourceMessage("tool", "tests/test_cache.py::test_tenant FAILED"),
            SourceMessage(
                "assistant", "\x60\x60\x60python path=cache.py\nreturn normalized_id\n\x60\x60\x60"
            ),
            SourceMessage("tool", "tests/test_cache.py::test_other PASSED"),
        ],
    )
    rows = mem.store.rows("u")
    seeds = {r["id"]: 0.1 for r in rows if r["role"] == "episode"}
    for q, weight, changed in (
        ("stale cache bug", 1, True),
        ("cache feature", 1, False),
        ("stale cache bug", 0, False),
    ):
        scores = dict(seeds)
        discriminate(mem.store, "u", q, scores, replace(policy, diagnostic_weight=weight), None)
        assert (scores != seeds) == changed
        if changed:
            promoted = {r["text"] for r in rows if scores.get(r["id"], 0) > 0.1}
            assert "tests/test_cache.py::test_tenant FAILED" in promoted
            assert "tests/test_cache.py::test_tenant PASSED" in promoted
    mem.close()


def test_qualified_call_edges_exclude_same_name_elsewhere(tmp_path):
    mem = CodingMemory(tmp_path / "graph")
    for req, path, body in (
        ("call", "pkg/app.py", "from .cache import key\ndef read(): return key()"),
        ("def", "pkg/cache.py", "def key(): return 1"),
        ("noise", "other/cache.py", "def key(): return 2"),
    ):
        mem.add(
            req,
            "u",
            req,
            [SourceMessage("assistant", f"\x60\x60\x60python path={path}\n{body}\n\x60\x60\x60")],
        )
    rows = mem.store.rows("u")
    ids = {r["request_id"]: r["id"] for r in rows}
    ranks = {ids["call"]: 1.0}
    discriminate(mem.store, "u", "fix read error", ranks, SearchPolicy(), None)
    assert set(ranks) == {ids["def"], ids["call"]}
    mem.close()


def test_only_post_vs_pre_disagreement_abstains(tmp_path):
    mem = CodingMemory(tmp_path / "phase")
    for i, test in enumerate(("test_a", "test_b")):
        mem.add(
            str(i),
            "u",
            str(i),
            [
                SourceMessage("user", f"stale cache {i}"),
                SourceMessage("tool", "tests/test_cache.py::test_a FAILED" if i else "old report"),
                SourceMessage(
                    "assistant", f"\x60\x60\x60py path=cache.py\nreturn {i}\n\x60\x60\x60"
                ),
                SourceMessage("tool", f"tests/test_cache.py::{test} PASSED"),
            ],
        )
    ranks = {r["id"]: 0.1 for r in mem.store.rows("u") if r["role"] == "episode"}
    assert len(ranks) == 2
    assert discriminate(mem.store, "u", "stale cache bug", ranks, SearchPolicy(), None) == {}
    mem.close()
