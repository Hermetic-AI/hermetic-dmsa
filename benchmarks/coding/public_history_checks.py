"""Validate an earlier public commit's own tests before recording a historical verdict."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.public_cases import candidate, checkout, independent_tests


def enrich(repo: Path, turn: dict[str, Any], cache: Path) -> dict[str, Any]:
    """Attach test output reproduced on historical revisions to the matching edit."""
    cache.mkdir(parents=True, exist_ok=True)
    saved = cache / (turn["request_id"] + ".json")
    if not saved.exists():
        case = candidate(repo, turn["request_id"], "history")
        checks = []
        for node in case["nodes"][:1]:
            for field in ("revision", "task"):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    checkout(repo, case[field], root)
                    code, detail = independent_tests(repo, case["task"], root, [node])
                if code in (0, 1):
                    checks.append(
                        {
                            "phase": field,
                            "role": "tool",
                            "content": f"{node} {'PASSED' if code == 0 else 'FAILED'}\n"
                            + detail[-450:],
                        }
                    )
        saved.write_text(json.dumps(checks), encoding="utf8")
    checks = json.loads(saved.read_text("utf8"))

    def evidence(phase: str) -> list[dict[str, str]]:
        return [
            {"role": "tool", "content": row["content"]} for row in checks if row["phase"] == phase
        ]

    subject, patch = turn["messages"]
    return {**turn, "messages": [subject, *evidence("revision"), patch, *evidence("task")]}
