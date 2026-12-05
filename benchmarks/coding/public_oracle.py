"""Accept only a traceable upstream human pointer to a passage already in the prior history."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from benchmarks.coding.public_cases import git
from benchmarks.coding.public_review import selected


def reference(
    lab: Path, repo: Path, case: dict[str, Any], turns: list[dict[str, Any]]
) -> str | None:
    """优先采用同一历史的人工盲选，其次核验历史提交中的引用。"""
    review = selected(lab, case, turns)
    if review is not None:
        return review
    path = lab / "human" / repo.name / (case["task"] + ".json")
    if not path.is_file():
        return None
    data = json.loads(path.read_text("utf8"))
    source, selector, quote = (data[k] for k in ("source", "selector", "quote"))
    if not all(re.fullmatch(r"[a-f0-9]{40}", ref) for ref in (source, selector)):
        raise ValueError("expected pinned commit hashes")
    if quote not in data["citation"]:
        raise ValueError("human citation does not identify the passage")
    for earlier, later in ((source, selector), (selector, case["revision"])):
        if subprocess.run(
            ["git", "merge-base", "--is-ancestor", earlier, later], cwd=repo, check=False
        ).returncode:
            raise ValueError("human pointer must precede the task")
    message = git(repo, "show", "-s", "--format=%B", selector).decode("utf8")
    if (
        source[:7] not in message
        or data["citation"] not in message
        or source[:7] not in data["citation"]
    ):
        raise ValueError("citation does not identify the historical source")
    if not quote.strip() or not any(
        quote in msg["content"] for t in turns if t["request_id"] == source for msg in t["messages"]
    ):
        raise ValueError("human evidence passage absent from allowed history")
    return quote
