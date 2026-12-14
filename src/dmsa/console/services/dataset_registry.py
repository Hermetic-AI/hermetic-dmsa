"""数据集注册表：合并 ``datasets/_manifest.json`` 与 ``data/vertical-eval/MANIFEST.json``。

两条清单的形状不同（前者只有路径与规模，后者带许可证与逐文件校验），这里统一成
一个注册表：路径一律脱敏成相对仓库根的标签，``available`` 由本地目录是否真实存在
决定。文件浏览与预览在 :mod:`dmsa.console.services.dataset_files`，只允许落在数据集
自身根目录内。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dmsa.console.path_guard import resolve_within
from dmsa.console.serializers import redact_path
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.dataset_registry")


@dataclass(frozen=True)
class DatasetEntry:
    """一个数据集条目：来源、许可证、规模、状态与受保护的本地根目录。"""

    key: str
    source: str
    kind: str
    repo: str
    url: str
    license: str
    note: str
    root: Path
    label: str
    size_bytes: int
    file_count: int
    status: str
    available: bool

    def to_dict(self) -> dict[str, Any]:
        """返回脱敏后的可序列化条目。"""
        return {
            "key": self.key,
            "source": self.source,
            "kind": self.kind,
            "repo": self.repo,
            "url": self.url,
            "license": self.license,
            "note": self.note,
            "path": self.label,
            "bytes": self.size_bytes,
            "files": self.file_count,
            "status": self.status,
            "available": self.available,
        }


def _load(path: Path) -> dict[str, Any]:
    """读取清单 JSON；缺失或损坏时返回空对象并记录原因。"""
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _logger.warning(
            "dataset manifest unreadable", file=path.name, error_type=type(exc).__name__
        )
        return {}
    return payload if isinstance(payload, dict) else {}


def _root(base: Path, raw: str) -> Path:
    """把清单里的路径解析成绝对路径；相对路径一律落在 base 之内。"""
    candidate = Path(raw).expanduser() if raw else base
    return candidate if candidate.is_absolute() else base / candidate


def _datasets_entry(settings: ConsoleSettings, key: str, item: dict[str, Any]) -> DatasetEntry:
    """把 ``datasets/_manifest.json`` 的一条记录转换成统一条目。"""
    kind = "github" if key.startswith("gh:") else "hf"
    repo = key.split(":", 1)[-1] if ":" in key else key
    base = "https://github.com/" if kind == "github" else "https://huggingface.co/datasets/"
    root = _root(settings.datasets_root, str(item.get("path") or ""))
    return DatasetEntry(
        key=key,
        source="datasets",
        kind=kind,
        repo=repo,
        url=base + repo,
        license=str(item.get("license") or "unknown"),
        note=str(item.get("note") or ""),
        root=root,
        label=redact_path(settings.repo_root, root),
        size_bytes=int(item.get("bytes") or 0),
        file_count=int(item.get("files") or 0),
        status=str(item.get("status") or "unknown"),
        available=root.is_dir(),
    )


def _vertical_entry(settings: ConsoleSettings, key: str, item: dict[str, Any]) -> DatasetEntry:
    """把 ``data/vertical-eval/MANIFEST.json`` 的一条记录转换成统一条目。"""
    root = settings.vertical_root
    status = "error" if item.get("error") else "ok"
    reachable = True
    try:
        root = resolve_within(settings.vertical_root, str(item.get("local_dir") or ""))
    except ConsoleError:
        status = "escapes_root"
        reachable = False
    raw_files = item.get("files")
    files: list[Any] = raw_files if isinstance(raw_files, list) else []
    size_bytes = 0
    for row in files:
        if isinstance(row, dict):
            size_bytes += int(row.get("bytes") or 0)
    return DatasetEntry(
        key=key,
        source="vertical",
        kind=str(item.get("kind") or "unknown"),
        repo=str(item.get("repo") or ""),
        url=str(item.get("url") or ""),
        license=str(item.get("license") or "unknown"),
        note=str(item.get("note") or item.get("error") or ""),
        root=root,
        label=redact_path(settings.repo_root, root),
        size_bytes=size_bytes,
        file_count=len(files),
        status=status,
        available=reachable and root.is_dir(),
    )


def entries(settings: ConsoleSettings) -> list[DatasetEntry]:
    """按来源顺序返回两个清单里的全部条目。"""
    datasets = _load(settings.datasets_root / "_manifest.json")
    vertical = _load(settings.vertical_root / "MANIFEST.json").get("entries")
    found = [
        _datasets_entry(settings, str(key), item)
        for key, item in sorted(datasets.items())
        if not str(key).startswith("_") and isinstance(item, dict)
    ]
    if isinstance(vertical, dict):
        found += [
            _vertical_entry(settings, str(key), item)
            for key, item in sorted(vertical.items())
            if isinstance(item, dict)
        ]
    return found


def registry(settings: ConsoleSettings) -> dict[str, Any]:
    """返回合并后的数据集注册表与两个来源的清单位置。"""
    rows = [entry.to_dict() for entry in entries(settings)]
    return {
        "items": rows,
        "total": len(rows),
        "available": sum(1 for row in rows if row["available"]),
        "sources": {
            "datasets": sum(1 for row in rows if row["source"] == "datasets"),
            "vertical": sum(1 for row in rows if row["source"] == "vertical"),
        },
        "manifests": {
            "datasets": redact_path(settings.repo_root, settings.datasets_root / "_manifest.json"),
            "vertical": redact_path(settings.repo_root, settings.vertical_root / "MANIFEST.json"),
        },
    }


def find(settings: ConsoleSettings, key: str) -> DatasetEntry:
    """按 key 定位数据集条目；未知 key 报错而不是回退到任意目录。"""
    for entry in entries(settings):
        if entry.key == key:
            return entry
    raise ConsoleError("unknown dataset key")
