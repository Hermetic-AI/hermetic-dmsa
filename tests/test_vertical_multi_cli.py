"""多数据集 CLI 摘要辅助函数的正常、异常与边界行为."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path
from typing import Any

from benchmarks.vertical.multi_cli import (
    _dataset_digest,
    _directory_stats,
    select_records,
)


def test_dataset_digest_for_file(tmp_path: Path) -> None:
    """正常路径：普通文件返回非空 SHA-256，内容变化时摘要变化."""
    path = tmp_path / "data.json"
    path.write_text("abc", encoding="utf-8")
    digest = _dataset_digest(path)
    assert digest is not None
    assert len(digest) == 64
    path.write_text("abd", encoding="utf-8")
    assert _dataset_digest(path) != digest


def test_dataset_digest_for_directory_returns_none(tmp_path: Path) -> None:
    """边界：目录不能读字节，必须返回 None 而不是抛 PermissionError."""
    directory = tmp_path / "dialog"
    directory.mkdir()
    assert _dataset_digest(directory) is None
    assert _dataset_digest(tmp_path / "missing.json") is None


def test_directory_stats_counts_files_and_bytes(tmp_path: Path) -> None:
    """正常路径：递归统计文件数与总字节；普通文件返回 (0, 0)."""
    directory = tmp_path / "dialog"
    (directory / "sub").mkdir(parents=True)
    (directory / "a.json").write_text("12345", encoding="utf-8")
    (directory / "sub" / "b.json").write_text("xy", encoding="utf-8")
    assert _directory_stats(directory) == (2, 7)
    assert _directory_stats(tmp_path / "missing") == (0, 0)
    file_path = tmp_path / "a.json"
    file_path.write_text("x", encoding="utf-8")
    assert _directory_stats(file_path) == (0, 0)


def _args(**overrides: Any) -> Namespace:
    defaults = {
        "sample": "sequential",
        "offset": 0,
        "limit": 2,
        "seed": 7,
        "sample_strategy": "proportional",
    }
    defaults.update(overrides)
    return Namespace(**defaults)


def _records() -> list[dict[str, Any]]:
    return [
        {"question_id": f"q{index}", "question_type": "a" if index < 3 else "b"}
        for index in range(6)
    ]


def test_select_records_sequential_window() -> None:
    """正常路径：sequential 仍按 offset/limit 取连续窗口."""
    selected, meta = select_records(_records(), _args(offset=1, limit=2))
    assert [item["question_id"] for item in selected] == ["q1", "q2"]
    assert meta["mode"] == "sequential"


def test_select_records_stratified_uses_seed_and_population() -> None:
    """正常路径：stratified 忽略 offset，记录种子与层配额."""
    selected, meta = select_records(
        _records(), _args(sample="stratified", limit=4)
    )
    assert len(selected) == 4
    assert meta["mode"] == "stratified"
    assert meta["seed"] == 7
    assert meta["population"] == 6
    assert sum(meta["strata_selected"].values()) == 4
