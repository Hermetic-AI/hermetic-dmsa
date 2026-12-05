"""Regression tests for lab-only controls independent of Ollama availability."""

from dataclasses import asdict

from benchmarks.coding.public_report import direction
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.gradient.release import evaluate
from tests.test_rsi_release import trials


def test_gate_requires_positive_bug_gain_and_all_noise_pairs():
    data = trials()
    for row in data["rows"]:
        row["baseline_exit"] = int(row["kind"] == "feature")
    assert evaluate(data)["status"] == "rejected"
    data = trials()
    data["rows"] = [
        r for r in data["rows"] if (r["repo"], r["task"], r["noise"]) != ("a", "1", "noisy")
    ]
    assert evaluate(data)["status"] == "insufficient_support"


def test_frozen_fixture_with_older_schema_preserves_requested_version(tmp_path):
    import json

    from dmsa.gradient.release import load_frozen
    from dmsa.gradient.replay_models import digest

    policy = asdict(RetrievalPolicy().search)
    del policy["observation_weight"], policy["slot_packing"]
    old_version = digest(policy)
    file = tmp_path / "legacy.json"
    file.write_text(json.dumps({"status": "released", "policy": policy, "version": old_version}))
    assert load_frozen(str(file)).artifact_version == old_version
    assert load_frozen(str(file)).search.observation_weight == 0


def test_outcome_direction_and_control_labels():
    assert [direction(*pair) for pair in ((1, 0), (0, 1), (1, 1), (0, 0))] == [
        "rescued",
        "harmed",
        "unchanged",
        "unchanged",
    ]


def test_only_an_accepted_artifact_is_written(tmp_path):
    from benchmarks.coding.public_snapshot import publish_accepted
    from dmsa.gradient.release import load_frozen

    assert publish_accepted(tmp_path, {"status": "rejected"}) is None
    assert not (tmp_path / "releases").exists()
    verdict = evaluate(trials())
    artifact = publish_accepted(tmp_path, verdict)
    assert load_frozen(str(artifact)).artifact_version == verdict["version"]
    assert publish_accepted(tmp_path, verdict) == artifact
