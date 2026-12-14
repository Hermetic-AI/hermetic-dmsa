"""审计本轮评测纪律要求保持不变的七个 SearchPolicy 默认值."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from dmsa.memory import SearchPolicy

POLICY_DEFAULTS_SNAPSHOT = {
    "score_floor_ratio": 0.45,
    "min_evidence": 4,
    "dense_weight": 1.0,
    "per_session_limit": 40,
    "per_path_limit": 12,
    "redundancy_threshold": 0.93,
    "evidence_limit": 200,
}


def policy_default_audit() -> dict[str, Any]:
    """直接读取当前 SearchPolicy，与七个冻结默认值比较."""
    current = asdict(SearchPolicy())
    values = {name: current.get(name) for name in POLICY_DEFAULTS_SNAPSHOT}
    changed = [
        name for name, expected in POLICY_DEFAULTS_SNAPSHOT.items() if values[name] != expected
    ]
    return {
        "expected": POLICY_DEFAULTS_SNAPSHOT,
        "current": values,
        "changed_fields": changed,
        "policy_defaults_changed": bool(changed),
        "note": "只审计七个指定策略字段；评测侧临时 SearchPolicy(dense_weight=0.0) 不改变默认值。",
    }
