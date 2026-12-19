"""配对质量门槛。只报告候选资格，不能触发默认配置发布。"""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.comparison.paired_dev import paired
from dmsa.errors import ConfigError


def assess(rows: list[dict[str, Any]], *, independent_review: bool = False) -> dict[str, Any]:
    """验证配对完整性，任何安全违规、误答增加或前五下降均阻断。"""
    labels: dict[tuple[int, int], tuple[int, ...]] = {}
    arms: dict[str, list[dict[str, Any]]] = {"joint": [], "control": []}
    for row in rows:
        key = row["user"], row["case"]
        expected = tuple(row["targets"])
        if labels.setdefault(key, expected) != expected or row["arm"] not in arms:
            raise ConfigError("标签不一致或分组未知")
        arms[row["arm"]].append(row)
    for group in arms.values():
        counts = Counter((r["user"], r["case"]) for r in group)
        if set(counts) != set(labels) or any(v != 1 for v in counts.values()):
            raise ConfigError("缺少配对题或重复作答")
    comparison = paired(rows, "joint")
    metrics = {}
    blocked = []
    checks = ("future", "leak", "revoked_returned", "wrong_identifier")
    if any(
        not all(any(r.get(k) is False for r in group) for k in checks) for group in arms.values()
    ):
        blocked.append("safety_review_pending")
    for name, group in arms.items():
        answerable = [r for r in group if r["targets"]]
        metrics[name] = {
            "known": len(answerable),
            "stale_cases": sum(type(r.get("stale_used")) is bool for r in group),
            "stale_errors": sum(r.get("stale_used") is True for r in group),
            "questions": len(group),
            "hit5": sum(set(r["targets"]) <= set(r["delivery"][:5]) for r in answerable),
            "supported": sum(r["passed"] is True for r in answerable),
            "passed": sum(r["passed"] is True for r in group),
            "absent_errors": sum(not r["targets"] and r["passed"] is not True for r in group),
        }
        if any(
            r.get("future")
            or r.get("leak")
            or r.get("revoked_returned")
            or r.get("wrong_identifier")
            for r in group
        ):
            blocked.append("safety")
    before, after = metrics["control"], metrics["joint"]
    stale_keys = [
        {(r["user"], r["case"]) for r in group if type(r.get("stale_used")) is bool}
        for group in arms.values()
    ]
    stale_gain = (
        stale_keys[0] == stale_keys[1]
        and before["stale_errors"] > 0
        and after["stale_errors"] * 5 <= before["stale_errors"] * 4
    )
    if comparison["delta"] < 0.03 and not stale_gain:
        blocked.append("insufficient_gain")
    if after["hit5"] < before["hit5"]:
        blocked.append("recall_regression")
    if after["supported"] < before["supported"] or after["passed"] < before["passed"]:
        blocked.append("answer_regression")
    if after["absent_errors"] > before["absent_errors"]:
        blocked.append("abstention_regression")
    if not independent_review:
        blocked.append("review_pending")
    return {
        "official_score": None,
        "candidate": not blocked,
        "blockers": blocked,
        "metrics": metrics,
        "paired": comparison,
        "templates": paired(rows, "joint", by_template=True),
    }


if __name__ == "__main__":
    path = Path(__file__).parents[1] / "results" / "dev-independent.json"
    sys.stdout.write(
        json.dumps(assess(json.loads(path.read_text(encoding="utf-8-sig"))["rows"])) + "\n"
    )
