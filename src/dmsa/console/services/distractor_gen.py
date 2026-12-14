"""确定性干扰项生成：按任务内容与种子生成可复现的噪声证据。

生成器只做模板填充，不调用任何模型：同一个 ``(seed, task_id)`` 永远得到同一批
干扰项，因此清单可以复现、可以审计，也可以直接进回放样本。
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dmsa.errors import ConsoleError

MAX_COUNT = 50
KINDS = ("lexical_lookalike", "failed_attempt", "stale_version", "opposite_condition", "irrelevant")
_TEMPLATES: dict[str, tuple[str, ...]] = {
    "lexical_lookalike": (
        "{path} {symbol} appears in a similar note, but the failure comes from another caller.",
        "An unrelated {path} refactor mentioned {symbol} without touching the reported behaviour.",
        "{path} {symbol} shows up in a review comment about naming only.",
    ),
    "failed_attempt": (
        "Tried tuning {symbol} in {path}; the problem reproduced under load.",
        "A workaround in {path} was reverted because {symbol} still misbehaved.",
        "Raising retries around {symbol} did not remove the failure in {path}.",
    ),
    "stale_version": (
        "Old {path} kept {symbol} in a global dict; the current layout is per-scope.",
        "A previous release of {path} exposed {symbol} with a different signature.",
        "Historic note: {path} used to validate {symbol} inline.",
    ),
    "opposite_condition": (
        "When {symbol} is disabled, {path} keeps the previous behaviour by design.",
        "For read-only callers {path} intentionally skips the {symbol} check.",
        "In batch mode {path} bypasses {symbol} to avoid lock contention.",
    ),
    "irrelevant": (
        "docs/release-notes.md updated the changelog and packaging metadata.",
        "src/ui/theme.css adjusted contrast for the settings page.",
        "README wording switched headings to sentence case.",
    ),
}


def generate_distractors(
    task: dict[str, Any],
    *,
    count: int,
    seed: int = 17,
    kinds: Sequence[str] = KINDS,
) -> list[dict[str, str]]:
    """为单个任务生成 ``count`` 条互不重复的干扰证据。"""
    if not isinstance(task, dict):
        raise ConsoleError("task must be an object")
    task_id = str(task.get("id") or "")
    target_path = str(task.get("target_path") or "")
    query = str(task.get("query") or "")
    if not task_id.strip() or not target_path.strip() or not query.strip():
        raise ConsoleError("task requires nonempty id, target_path and query")
    if type(count) is not int or not 1 <= count <= MAX_COUNT:
        raise ConsoleError(f"count must be an integer between 1 and {MAX_COUNT}")
    if type(seed) is not int or seed < 0:
        raise ConsoleError("seed must be a nonnegative integer")
    selected = [str(kind) for kind in kinds]
    if not selected or any(kind not in _TEMPLATES for kind in selected):
        raise ConsoleError(f"kinds must be a nonempty subset of {list(KINDS)}")
    rng = random.Random(f"{seed}:{task_id}")
    symbol = Path(target_path).stem or "target"
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for index in range(count):
        kind = selected[index % len(selected)]
        text = rng.choice(_TEMPLATES[kind]).format(
            path=target_path, symbol=symbol, task=task_id, query=query
        )
        while text in seen:
            text = f"{text} (variant {len(seen)})"
        seen.add(text)
        items.append({"kind": kind, "text": text})
    return items
