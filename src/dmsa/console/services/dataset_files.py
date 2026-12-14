"""数据集文件浏览与预览：受限遍历、符号链接逃逸防护与 32 MB 解析上限。

预览永远不解析超过 32 MB 的文件（LongMemEval 的清洗快照约 3 GB），只回元数据与
本地流式读取提示；可解析的文件也只回显前若干条记录与截断后的字符串。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from dmsa.console.path_guard import is_within, resolve_within
from dmsa.console.services.dataset_registry import DatasetEntry
from dmsa.errors import ConsoleError

MAX_PREVIEW_BYTES = 32 * 1024 * 1024
MAX_PREVIEW_RECORDS = 20
MAX_TEXT_CHARS = 400
MAX_LIST_ENTRIES = 500
MAX_DEPTH = 4
TEXT_SUFFIXES = frozenset({".md", ".txt", ".rst", ".log", ".py", ".toml", ".yml", ".yaml"})
BINARY_SUFFIXES = frozenset(
    {".parquet", ".gz", ".zip", ".bin", ".arrow", ".safetensors", ".npy", ".npz", ".pdf"}
)
CLI_HINT = (
    "console previews are capped at 32 MB; inspect this file locally with a streaming "
    "reader (for example `head -c 1048576 <file>` or a chunked JSON reader)"
)


def _walk(
    root: Path, start: Path, depth: int, limit: int
) -> tuple[list[dict[str, Any]], int, bool]:
    """受限深度遍历目录；逃逸根目录的符号链接只计数不回显。"""
    items: list[dict[str, Any]] = []
    skipped = 0
    truncated = False
    stack: list[tuple[Path, int]] = [(start, 0)]
    visited = {start}
    while stack:
        current, level = stack.pop()
        if level >= depth:
            continue
        for child in sorted(current.iterdir(), key=lambda path: path.name):
            if len(items) >= limit:
                truncated = True
                stack.clear()
                break
            try:
                target = child.resolve()
                stat = target.stat()
            except OSError:
                skipped += 1
                continue
            if not is_within(root, target):
                skipped += 1
                continue
            directory = target.is_dir()
            items.append(
                {
                    "path": target.relative_to(root).as_posix(),
                    "name": child.name,
                    "kind": "dir" if directory else "file",
                    "bytes": 0 if directory else stat.st_size,
                    "modified_at": stat.st_mtime,
                }
            )
            if directory and level + 1 < depth and target not in visited:
                visited.add(target)
                stack.append((target, level + 1))
    items.sort(key=lambda item: str(item["path"]))
    return items, skipped, truncated


def list_files(
    entry: DatasetEntry, relative: str = "", depth: int = 1, limit: int = 200
) -> dict[str, Any]:
    """列出数据集目录下的文件与子目录。"""
    if not entry.available:
        raise ConsoleError("dataset directory is not available")
    if isinstance(depth, bool) or not isinstance(depth, int) or not 1 <= depth <= MAX_DEPTH:
        raise ConsoleError(f"depth must be an integer between 1 and {MAX_DEPTH}")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ConsoleError("limit must be a positive integer")
    root = entry.root.expanduser().resolve()
    start = resolve_within(root, relative or ".")
    if not start.is_dir():
        raise ConsoleError("path is not a directory")
    capped = min(limit, MAX_LIST_ENTRIES)
    items, skipped, truncated = _walk(root, start, depth, capped)
    return {
        "key": entry.key,
        "path": start.relative_to(root).as_posix(),
        "depth": depth,
        "limit": capped,
        "items": items,
        "total": len(items),
        "skipped": skipped,
        "truncated": truncated,
    }


def _shrink(value: Any, depth: int = 0) -> Any:
    """把预览值截断到可安全返回的规模。"""
    if isinstance(value, str):
        return value[:MAX_TEXT_CHARS]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if depth >= 4:
        return "..."
    if isinstance(value, dict):
        return {str(key): _shrink(item, depth + 1) for key, item in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [_shrink(item, depth + 1) for item in list(value)[:20]]
    return str(value)[:MAX_TEXT_CHARS]


def _records(kind: str, records: list[Any], total: int, limit: int) -> dict[str, Any]:
    """组装统一的预览载荷。"""
    return {
        "preview": True,
        "kind": kind,
        "records": records,
        "record_count": total,
        "truncated": total > limit,
    }


def _refusal(reason: str) -> dict[str, Any]:
    """返回不解析文件的预览拒绝载荷。"""
    return {"preview": False, "reason": reason, "cli_hint": CLI_HINT}


def _text_preview(target: Path) -> dict[str, Any]:
    """返回纯文本文件的开头片段。"""
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ConsoleError(f"cannot read {target.name}") from exc
    return {
        "preview": True,
        "kind": "text",
        "text": text[: MAX_TEXT_CHARS * 10],
        "truncated": len(text) > MAX_TEXT_CHARS * 10,
    }


def _json_preview(target: Path, limit: int) -> dict[str, Any]:
    """解析 JSON 文件并只回显前若干条记录。"""
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _refusal(f"invalid JSON: {type(exc).__name__}")
    if isinstance(payload, list):
        return _records("array", [_shrink(item) for item in payload[:limit]], len(payload), limit)
    if isinstance(payload, dict):
        body = {**payload, "keys": sorted(str(key) for key in payload)[:40]}
        return _records("object", [_shrink(body)], 1, limit)
    return _refusal("JSON root is neither an object nor an array")


def _jsonl_preview(target: Path, limit: int) -> dict[str, Any]:
    """逐行解析 JSONL，只读取前若干行。"""
    records: list[Any] = []
    total = 0
    try:
        with target.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.strip():
                    continue
                total += 1
                if len(records) < limit:
                    try:
                        records.append(_shrink(json.loads(line)))
                    except ValueError:
                        records.append({"error": "line is not valid JSON"})
    except OSError as exc:
        raise ConsoleError(f"cannot read {target.name}") from exc
    return _records("jsonl", records, total, limit)


def _csv_preview(target: Path, limit: int) -> dict[str, Any]:
    """读取 CSV 表头与前若干行。"""
    table: list[list[str]] = []
    columns: list[str] = []
    try:
        with target.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            columns = [str(item)[:MAX_TEXT_CHARS] for item in next(reader, [])]
            for row in reader:
                if len(table) >= limit:
                    break
                table.append([str(item)[:MAX_TEXT_CHARS] for item in row])
    except (OSError, csv.Error) as exc:
        raise ConsoleError(f"cannot read {target.name}") from exc
    return {**_records("table", table, len(table), limit), "columns": columns}


def preview(entry: DatasetEntry, relative: str, limit: int = MAX_PREVIEW_RECORDS) -> dict[str, Any]:
    """预览数据集文件；超大或二进制文件只返回元数据与本地读取提示。"""
    if not entry.available:
        raise ConsoleError("dataset directory is not available")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_PREVIEW_RECORDS
    ):
        raise ConsoleError(f"limit must be an integer between 1 and {MAX_PREVIEW_RECORDS}")
    root = entry.root.expanduser().resolve()
    target = resolve_within(root, relative)
    if not target.is_file():
        raise ConsoleError("path is not a file")
    size = target.stat().st_size
    suffix = target.suffix.lower()
    base = {
        "key": entry.key,
        "path": target.relative_to(root).as_posix(),
        "bytes": size,
        "suffix": suffix,
    }
    if size > MAX_PREVIEW_BYTES:
        return {**base, **_refusal("file exceeds the 32 MB console preview limit")}
    if suffix in BINARY_SUFFIXES:
        return {**base, **_refusal(f"{suffix} is not previewable in the console")}
    if suffix == ".json":
        return {**base, **_json_preview(target, limit)}
    if suffix in {".jsonl", ".ndjson"}:
        return {**base, **_jsonl_preview(target, limit)}
    if suffix == ".csv":
        return {**base, **_csv_preview(target, limit)}
    if suffix in TEXT_SUFFIXES:
        return {**base, **_text_preview(target)}
    return {**base, **_refusal("unsupported file type")}
