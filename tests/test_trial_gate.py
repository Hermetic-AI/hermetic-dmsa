"""验证质量门槛不能被空答或遗漏样本绕过。"""

from typing import Any

import pytest

from benchmarks.comparison.trial_gate import assess
from dmsa.errors import ConfigError


def _rows() -> list[dict[str, Any]]:
    return [
        {
            "arm": arm,
            "user": i,
            "case": i,
            "targets": [1] if i else [],
            "passed": True,
            "future": False,
            "leak": False,
            "revoked_returned": False,
            "wrong_identifier": False,
            "delivery": [1, 2] if arm == "joint" else [2, 1],
        }
        for arm in ("control", "joint")
        for i in range(2)
    ]


def test_review() -> None:
    assert assess(_rows())["blockers"] == ["review_pending"]
    assert assess(_rows(), independent_review=True)["candidate"]


def test_regression() -> None:
    rows = _rows()
    rows[2]["passed"] = False
    rows[3]["leak"] = True
    result = assess(rows, independent_review=True)
    assert set(result["blockers"]) == {"safety", "answer_regression", "abstention_regression"}


def test_missing_safety() -> None:
    rows = _rows()
    for row in rows:
        row.pop("future")
    assert not assess(rows, independent_review=True)["candidate"]


def test_stale() -> None:
    rows = _rows()
    for row in rows:
        row["delivery"] = [1, 2]
        row["stale_used"] = row["arm"] == "control"
    assert assess(rows, independent_review=True)["candidate"]


def test_incomplete() -> None:
    with pytest.raises(ConfigError):
        assess(_rows()[1:])
    with pytest.raises(ConfigError):
        assess(_rows() * 2)
