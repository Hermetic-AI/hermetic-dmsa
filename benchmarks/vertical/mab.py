"""MemoryAgentBench 适配层：把四维能力子集转成 LongMemEval 形状的评测记录.

MemoryAgentBench 每个 parquet 行是「一段长上下文 + 若干问题 + 每题的可接受答案」，
没有会话边界，也没有会话级证据标注。转换口径：

- 上下文按 ``Document N:`` / ``Dialogue N:`` 标记切块；没有标记时按
  ``block_chars`` 字符切块，每块作为一个伪会话写入 DMSA；
- ``answer_session_ids`` 恒为空，证据召回按"无 gold"处理；
- ``Long_Range_Understanding`` 的参考答案是长摘要，确定性判分不可用，
  必须依赖 judge（未标定）；其余子集用 substring / token-F1。
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalDatasetError, VerticalDependencyError

_MARKER_RE = re.compile(r"(?m)^(?:Document|Dialogue)\s+\d+\s*:")
DEFAULT_BLOCK_CHARS = 4000


def _parquet() -> Any:
    """按需导入 pyarrow.parquet；缺失时抛评测侧依赖错误."""
    try:
        return importlib.import_module("pyarrow.parquet")
    except ImportError as exc:  # pragma: no cover - 取决于本机环境
        raise VerticalDependencyError(
            "reading MemoryAgentBench parquet requires pyarrow"
        ) from exc


def split_context(context: str, *, block_chars: int = DEFAULT_BLOCK_CHARS) -> list[str]:
    """把长上下文切成伪会话文本块（保序、丢弃空块）."""
    text = str(context)
    if not text.strip():
        return []
    starts = [match.start() for match in _MARKER_RE.finditer(text)]
    if len(starts) >= 2:
        bounds = [*starts, len(text)]
        blocks = [text[bounds[index] : bounds[index + 1]] for index in range(len(starts))]
    else:
        blocks = [
            text[start : start + block_chars] for start in range(0, len(text), block_chars)
        ]
    return [block.strip() for block in blocks if block.strip()]


def _golds(answers: Any, index: int) -> list[str]:
    """取第 index 题的可接受答案列表，容忍标量与缺失."""
    if not isinstance(answers, list) or index >= len(answers):
        return []
    item = answers[index]
    if isinstance(item, list):
        return [str(value) for value in item if str(value).strip()]
    return [str(item)] if str(item).strip() else []


def load_mab(
    path: str | Path,
    *,
    limit: int = 0,
    block_chars: int = DEFAULT_BLOCK_CHARS,
    max_context_chars: int = 0,
    subset: str = "",
) -> list[dict[str, Any]]:
    """载入 MemoryAgentBench parquet 并转成 LongMemEval 形状的记录列表.

    Args:
        path: 某个子集的 parquet 文件。
        limit: 大于 0 时只取前 ``limit`` 条记录。
        block_chars: 无标记时的切块字符数。
        max_context_chars: 大于 0 时先截断上下文（控制写入成本）。
        subset: 写进 ``question_type`` 的子集名；留空则用文件名。

    Raises:
        VerticalDatasetError: 结构不符合契约或没有任何可用题目。
        VerticalDependencyError: 本机缺少 pyarrow。
    """
    if block_chars <= 0:
        raise VerticalDatasetError("block_chars must be positive")
    table = _parquet().read_table(Path(path))
    rows = table.to_pylist()
    if not rows:
        raise VerticalDatasetError("mab parquet has no rows")
    name = subset or Path(path).stem.split("-")[0]
    records: list[dict[str, Any]] = []
    for row_index, row in enumerate(rows):
        context = str(row.get("context") or "")
        if max_context_chars > 0:
            context = context[:max_context_chars]
        blocks = split_context(context, block_chars=block_chars)
        if not blocks:
            continue
        questions = row.get("questions")
        if not isinstance(questions, list):
            continue
        metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        question_ids = metadata.get("question_ids") or metadata.get("qa_pair_ids") or []
        question_types = metadata.get("question_types") or []
        for index, question in enumerate(questions):
            text = str(question).strip()
            if not text:
                continue
            golds = _golds(row.get("answers"), index)
            if not golds:
                continue
            question_type = (
                str(question_types[index])
                if isinstance(question_types, list) and index < len(question_types)
                else name
            )
            question_id = (
                str(question_ids[index])
                if isinstance(question_ids, list) and index < len(question_ids)
                else f"{name}-{row_index}-{index}"
            )
            session_ids = [f"mab-{row_index}-{i:05d}" for i in range(len(blocks))]
            records.append(
                {
                    "question_id": question_id,
                    "question_type": question_type,
                    "question": text,
                    "question_date": "",
                    "answer": golds[0],
                    "answer_session_ids": [],
                    "haystack_session_ids": session_ids,
                    "haystack_dates": ["" for _ in blocks],
                    "haystack_sessions": [
                        [{"role": "user", "content": block}] for block in blocks
                    ],
                    "subset": name,
                }
            )
            if limit and len(records) >= limit:
                return records
    if not records:
        raise VerticalDatasetError("mab produced no records")
    return records
