"""预算消融回执的按臂汇总：只做计数，不做任何生成或判分。"""

from __future__ import annotations

from typing import Any


def summarize(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """按臂统计首轮完整率、可应用率、通过率、证据使用类别与截断标记。"""
    by_arm: dict[str, dict[str, Any]] = {}
    for row in rows:
        bucket = by_arm.setdefault(row["arm"], {"rows": 0, "first_complete": 0})
        bucket["rows"] += 1
        bucket["first_complete"] += int(row["first_complete"])
        bucket["applicable"] = bucket.get("applicable", 0) + int(row["edit_status"] == "edited")
        bucket["passed"] = bucket.get("passed", 0) + int(row["pass"])
        bucket["unscorable"] = bucket.get("unscorable", 0) + int(row["unscorable"])
        bucket["incomplete_generation"] = bucket.get("incomplete_generation", 0) + int(
            row.get("status") == "incomplete_generation"
        )
        bucket["schema_fallback"] = bucket.get("schema_fallback", 0) + int(
            any(attempt.get("schema_fallback") for attempt in row["attempts"])
        )
        bucket["prompt_truncated"] = bucket.get("prompt_truncated", 0) + sum(
            1 for attempt in row["attempts"] if attempt["prompt_truncated"]
        )
        final = row["attempts"][-1] if row["attempts"] else None
        if final:
            categories = bucket.setdefault("categories", {})
            categories[final["category"]] = categories.get(final["category"], 0) + 1
            bucket["evidence_truncated"] = bucket.get("evidence_truncated", 0) + int(
                final["evidence_truncated"]
            )
    return by_arm
