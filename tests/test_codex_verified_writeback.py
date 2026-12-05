"""验证后写回的契约：测试必须覆盖本次改动，失败留在本地。"""

import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def hook():
    path = Path(__file__).resolve().parents[1] / "integrations/codex/verified_writeback.py"
    spec = importlib.util.spec_from_file_location("verified_writeback", path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_unverified_candidate_stays_local(hook, tmp_path):
    calls = []
    payload = {"session_id": "session", "turn_id": "turn", "cwd": str(tmp_path)}
    assert hook.deliver(payload, tmp_path / "state", calls.append) == "no_evidence"
    assert not calls


def test_changed_snapshot_blocks_write(hook, tmp_path, monkeypatch):
    payload = {"session_id": "session", "turn_id": "turn", "cwd": str(tmp_path)}
    proof = {"workspace": str(tmp_path), "snapshot": "old", "content": "proof"}
    monkeypatch.setattr(hook, "read_proof", lambda *_: proof)
    monkeypatch.setattr(hook, "snapshot", lambda _: ("new", {"app.py"}))
    calls = []
    assert hook.deliver(payload, tmp_path / "state", calls.append) == "changed_since_check"
    assert not calls


def git(root, *args):
    import subprocess

    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def pilot(tmp_path):
    import sys

    root = tmp_path / "pilot"
    root.mkdir()
    git(root, "init")
    (root / "app.py").write_text("PRICE = 1\n", encoding="utf-8")
    (root / "check_price.py").write_text("from app import PRICE\nassert PRICE == 2\n")
    git(root, "add", ".")
    git(root, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "init")
    (root / "app.py").write_text("PRICE = 2\n", encoding="utf-8")
    config = {
        "workspace": str(root),
        "repo": "pilot-price",
        "checks": {
            "price-regression": {
                "argv": [sys.executable, "-B", "check_price.py"],
                "paths": ["app.py"],
            }
        },
    }
    candidate = {
        "check": "price-regression",
        "symptom": "Price was incorrectly set to one.",
        "condition": "When using the default price for this catalog.",
        "lesson": "The catalog default price must be two.",
    }
    return root, tmp_path / "state", config, candidate


def test_record_failure_can_retry_and_duplicate_is_ignored(hook, pilot):
    root, state, config, candidate = pilot
    assert hook.stage(root, "session", state, config, candidate) == "verified"
    payload = {"session_id": "session", "cwd": str(root)}
    seen = []

    def record(args):
        seen.append(args)
        if len(seen) == 1:
            raise hook.WritebackError("unavailable")
        return {"stored": True}

    assert hook.deliver(payload, state, record) == "record_failed"
    assert hook.deliver(payload, state, record) == "stored"
    assert hook.deliver(payload, state, record) == "already_stored"
    assert len(seen) == 2
    assert seen[0] == seen[1]


def test_unrelated_edit_or_failed_check_stays_unverified(hook, pilot):
    root, state, config, candidate = pilot
    extra = root / "unrelated.py"
    extra.write_text("other = True\n")
    assert hook.stage(root, "session", state, config, candidate) == "uncovered_changes"
    extra.unlink()
    (root / "app.py").write_text("PRICE = 3\n")
    assert hook.stage(root, "session", state, config, candidate) == "check_failed"
    calls = []
    assert (
        hook.deliver({"session_id": "session", "cwd": str(root)}, state, calls.append)
        == "unverified"
    )
    assert not calls


def test_stop_cli_writes_real_mcp_record_scoped_to_repo(hook, pilot, tmp_path, monkeypatch):
    import json
    import subprocess
    import sys

    root, state, config, candidate = pilot
    db = tmp_path / "memory.sqlite"
    monkeypatch.setenv("DMSA_CODING_MEMORY_PATH", str(db))
    monkeypatch.setenv("DMSA_CODING_MEMORY_SCOPE", "codex-integration")
    monkeypatch.setenv("DMSA_CODING_MEMORY_PYTHON", sys.executable)
    assert hook.stage(root, "author-session", state, config, candidate) == "verified"
    result = subprocess.run(
        [sys.executable, hook.__file__, "stop", "--state", str(state)],
        input=json.dumps(
            {"hook_event_name": "Stop", "session_id": "author-session", "cwd": str(root)}
        ),
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=20,
    )
    assert "status=stored" in result.stderr, result.stderr
    query = "catalog default price"
    same = hook._call_mcp("dmsa_coding_memory_search", {"query": query, "repo": "pilot-price"})
    other = hook._call_mcp("dmsa_coding_memory_search", {"query": query, "repo": "other-repo"})
    assert any("must be two" in hit["content"] for hit in same["hits"])
    assert not other["hits"]


def test_stage_rejects_sensitive_candidate_without_retaining_payload(hook, pilot):
    root, state, config, candidate = pilot
    candidate["lesson"] = "api_key=sk_exampleSyntheticFixture"
    with pytest.raises(hook.WritebackError, match="invalid_or_sensitive_summary"):
        hook.stage(root, "session", state, config, candidate)
    stored = hook.read_proof(state, root, "session")
    assert stored == {"workspace": str(root), "state": "candidate"}


def test_uncovered_index_only_edit_blocks_writeback(hook, pilot):
    root, state, config, candidate = pilot
    other = root / "check_price.py"
    original = other.read_bytes()
    other.write_bytes(original + b"\n# unrelated index-only change\n")
    git(root, "add", "--", other.name)
    other.write_bytes(original)
    assert hook.stage(root, "session", state, config, candidate) == "uncovered_changes"
