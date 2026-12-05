"""从比赛 HTTP Add/Search 检验证据链、缺失项以及用户隔离。"""

from fastapi.testclient import TestClient

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory


def test_competition_evidence_links_require_visible_source_and_validation(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2, diagnostic_weight=0.0)
    mem = CodingMemory(tmp_path / "mem", policy=policy.search)
    with TestClient(
        create_app(mem, "k", IntegratedRSI(mem, frozen=policy)),
        headers={"Authorization": "Bearer k"},
    ) as client:

        def add(key, texts, repo="app"):
            result = client.post(
                "/add",
                json={
                    "repo": repo,
                    "user_id": "u",
                    "session_id": key,
                    "request_id": key,
                    "messages": [{"role": role, "content": body} for role, body in texts],
                },
            )
            assert result.is_success, result.text

        def chain(**extra):
            result = client.post(
                "/search",
                json={
                    "repo": "app",
                    "user_id": "u",
                    "query": "wrapper subtotal",
                    "top_k": 1,
                    **extra,
                },
            )
            assert result.is_success, result.text
            return result.json()["data"][0]["content"].split("[request=")[0]

        entry = (
            "```python path=p/api.py\nfrom .impl import total\n"
            "def wrapper():\n    return total()\n```"
        )
        backend = "```python path=p/impl.py\ndef total():\n    return 4\n```"
        add("e", [("assistant", entry)])
        add("wrong", [("assistant", backend)], "another")
        assert "entry=p/api.py::wrapper @" in chain()
        assert "implementation=missing\npatch_check=missing" in chain()
        add("b", [("assistant", backend), ("tool", "tests/p/test_impl.py::test_total PASSED")])
        assert "implementation=p/impl.py::total @" in chain()
        assert "patch_check=tests/p/test_impl.py::test_total PASSED @" in chain()
        assert "implementation=missing" in chain(known_at_revision=1)
    mem.close()


def test_shadowed_import_has_no_backend():
    from dmsa.memory.kernel.history_chain import _locations

    for body in (
        "def wrapper(total): return total()",
        "def wrapper():\n    total = lambda: 0\n    return total()",
    ):
        loc = _locations("```python path=p/api.py\nfrom .impl import total\n" + body + "\n```")
        assert loc == {"p/api.py::wrapper": set()}


def test_only_adjacent_grounded_tool_frames_form_a_link():
    from dmsa.memory.kernel.history_chain import _locations

    a = '  File "pkg/front.py", line 20, in open_item'
    b = '  File "pkg/backend.py", line 15, in load_item'
    trace = "Traceback (most recent call last):\n" + a + "\n    return load_item()\n" + b
    assert _locations(trace, "tool")["pkg/front.py::open_item"] == {"pkg/backend.py::load_item"}
    assert not _locations(trace, "assistant")
    gap = trace.replace(b, '  File "/external/other.py", line 2, in call\n' + b)
    assert not _locations(gap, "tool")["pkg/front.py::open_item"]


def test_changed_global_binding_does_not_link_old_import():
    from dmsa.memory.kernel.history_chain import _locations

    source = (
        "```python path=p/api.py\nfrom .impl import total\ntotal = local\n"
        "def wrapper(): return total()\n```"
    )
    assert _locations(source)["p/api.py::wrapper"] == set()


def test_competition_multifile_diff_delivers_verified_target(tmp_path):
    from benchmarks.coding.chain_trials import _http
    from benchmarks.coding.public_history import pack_diff
    from dmsa.memory.kernel.history_chain import _locations

    def section(path, lines):
        return (
            f"diff --git a/{path} b/{path}\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1,{len(lines)} @@\n" + "".join("+" + v + "\n" for v in lines)
        )

    source = section(
        "p/api.py", ["from .impl import total", "def wrapper():", "    return total()"]
    )
    backend = section("p/impl.py", ["def total():", "    return 4"])
    raw = source + backend
    body = pack_diff(raw, 1800)
    assert len(body) <= 1800
    turn = {
        "request_id": "r",
        "session_id": "s",
        "messages": [{"role": "assistant", "content": body}],
    }
    text, _, _ = _http([turn], {"repo": "app", "query": "wrapper subtotal"}, 2, tmp_path)
    assert "entry=p/api.py::wrapper @" in text
    assert "implementation=p/impl.py::total @" in text
    assert "patch_check=missing" in text
    shadow = source.replace("def wrapper()", "def wrapper(total)")
    assert not _locations(shadow)["p/api.py::wrapper"]
    assert not _locations(source.replace("+1,3", "+1,6"))["p/api.py::wrapper"]
    assert len(pack_diff(raw, 123)) <= 123


def test_diff_retains_typed_sibling_and_abstains_on_gaps():
    from benchmarks.coding.public_history import pack_diff
    from dmsa.memory.kernel.history_chain import _locations

    head = "diff --git a/p/api.py b/p/api.py\n--- a/p/api.py\n+++ b/p/api.py\n"
    changed = "@@ -40,2 +40,3 @@\n from .impl import total\n def wrapper():\n+    return total()\n"
    assert _locations(head + changed)["p/api.py::wrapper"] == {"p/impl.py::total"}
    separated = changed.replace(" def wrapper()", "@@ -52 +52,2 @@\n def wrapper()")
    assert not _locations(head + separated)["p/api.py::wrapper"]
    other = (
        "diff --git a/p/impl.py b/p/impl.py\n--- a/p/impl.py\n+++ b/p/impl.py\n"
        "@@ -1 +1,3 @@\n from typing import Any\n+def total():\n+    return 1\n"
    )
    packed = pack_diff(head + changed + other, 1800)
    assert "+++ b/p/impl.py" in packed
    assert "+++ b/p/api.py" in packed


def test_pack_diff_never_returns_a_partially_cut_hunk():
    from benchmarks.coding.public_history import pack_diff

    header = "diff --git a/p.py b/p.py\n--- a/p.py\n+++ b/p.py\n"
    large = "@@ -2 +2 @@\n-old_value\n+" + "x" * 200 + "\n"
    packed = pack_diff(header + large, 110)
    assert "-old_value" not in packed
    assert "@@ -2 +2 @@" not in packed
    short = "@@ -8 +8 @@\n-old()\n+new()\n"
    assert "-old()\n+new()" in pack_diff(header + large + short, 110)
