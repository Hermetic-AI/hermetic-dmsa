"""盲选材料只允许回引题目当时可见的历史原文。"""

import json

import pytest

from benchmarks.coding.public_oracle import reference
from benchmarks.coding.public_review import packet


def test_blind_reference_uses_only_disclosed_history_offsets(tmp_path):
    case = {"task": "future", "query": "cache stale", "nodes": ["hidden"]}
    turns = [{"request_id": "past", "messages": [{"role": "tool", "content": "old cache stale"}]}]
    item = packet(case, turns)
    assert "future" not in str(item)
    assert "hidden" not in str(item)
    assert reference(tmp_path, tmp_path, case, turns) is None
    folder = tmp_path / "human-review"
    folder.mkdir()
    file = folder / (item["review_id"] + ".json")
    label = {
        "review_id": item["review_id"],
        "reviewer": "r1",
        "decision": "selected",
        "source": "past",
        "message": 0,
        "start": 4,
        "end": 15,
        "quote": "cache stale",
    }
    file.write_text(json.dumps(label))
    assert reference(tmp_path, tmp_path, case, turns) == "cache stale"
    file.write_text(json.dumps({**label, "quote": "invented"}))
    with pytest.raises(ValueError, match="offset"):
        reference(tmp_path, tmp_path, case, turns)
    file.write_text(json.dumps({**label, "decision": "insufficient_history"}))
    assert reference(tmp_path, tmp_path, case, turns) == ""
