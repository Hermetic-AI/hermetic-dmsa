"""新题集的隔离、回退、断点与报告计分约束。"""

import json
from collections import Counter
from pathlib import Path
from unittest.mock import Mock

import pytest

from benchmarks.p61 import run
from benchmarks.p61.data import GROUPS, cases
from benchmarks.p61.results import paired, validate
from dmsa.errors import ConsoleError


def test_distribution() -> None:
    data = cases()
    assert len(data) == len({c["query"] for c in data}) == 120
    assert len({c["story"] for c in data}) == 40
    assert {len(c["texts"]) for c in data} >= {4, 5, 6, 12, 16, 24, 30}
    assert Counter(c["kind"] for c in data) == {
        "长历史": 30,
        "嵌套": 36,
        "交叉": 30,
        "多人撤回": 24,
    }
    assert sum(len(c["texts"]) for c in data[::3]) == 310
    for c in data:
        assert len(c["fields"]) == len(c["texts"])
        assert set(c["keep"]) <= set(c["texts"])


def test_checkpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = next(c for c in cases() if len(c["texts"]) == 30)
    spy = Mock(return_value="模型回答")
    monkeypatch.setattr(run, "answer", spy)
    path = tmp_path / "trial.json"
    run.evaluate(c, {}, path)
    row = json.loads(path.read_text("utf8"))
    assert row["bundle"]["status"] == row["audit"]["status"] == "skipped"
    assert row["P3.4"]["keep"] == row["P3.5"]["keep"]
    assert all(len(call.args) == 2 and call.args[0] == c["query"] for call in spy.call_args_list)
    assert spy.call_count == len({tuple(row[g]["keep"]) for g in GROUPS})
    run.evaluate(c, {}, path)
    assert spy.call_count == len(row["answers"])
    validate(c, row, {})
    row["P3"]["correct"] = True
    with pytest.raises(ConsoleError):
        validate(c, row, {})
    with pytest.raises(ConsoleError):
        run.evaluate(c, {"unexpected": True}, path)


def test_cluster() -> None:
    rows = [
        {"story": s, "a": {"correct": False}, "b": {"correct": True}}
        for s in ("a", "b")
        for _ in range(3)
    ]
    summary = paired(rows, "a", "b", "correct")
    assert summary["wins"] == 6
    assert summary["interval"] == [100.0, 100.0]
