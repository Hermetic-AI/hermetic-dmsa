"""数据集文件浏览与预览的参数校验边界。

直接调用 :mod:`dmsa.console.services.dataset_files`，覆盖能力与参数校验、
深度遍历与符号链接逃逸；预览的体积、后缀与内容分支见
:mod:`tests.test_console_dataset_preview`。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dmsa.console.services import dataset_files
from dmsa.console.services.dataset_registry import DatasetEntry
from dmsa.errors import ConsoleError


def make_entry(root: Path, *, available: bool = True) -> DatasetEntry:
    """构造一个指向 root 的数据集条目。"""
    return DatasetEntry(
        key="acme/ds",
        source="datasets",
        kind="github",
        repo="acme/ds",
        url="https://github.com/acme/ds",
        license="mit",
        note="fixture",
        root=root,
        label="datasets/external/acme__ds",
        size_bytes=0,
        file_count=0,
        status="ok",
        available=available,
    )


@pytest.fixture
def dataset_root(tmp_path: Path) -> Path:
    """准备一个带嵌套目录与多种后缀的数据集根目录。"""
    root = tmp_path / "ds"
    (root / "nested" / "deep").mkdir(parents=True)
    (root / "notes.md").write_text("# notes\nhello", encoding="utf-8")
    (root / "rows.csv").write_text("id,text\n1,a\n2,b\n3,c\n", encoding="utf-8")
    rows = [{"id": index} for index in range(5)]
    (root / "array.json").write_text(json.dumps(rows), encoding="utf-8")
    (root / "object.json").write_text(json.dumps({"b": 2, "a": 1}), encoding="utf-8")
    (root / "scalar.json").write_text("42", encoding="utf-8")
    (root / "broken.json").write_text("{not json", encoding="utf-8")
    (root / "lines.jsonl").write_text('{"a": 1}\n\n{"a": 2}\nnot-json\n', encoding="utf-8")
    (root / "blob.parquet").write_bytes(b"PAR1")
    (root / "unknown.xyz").write_text("opaque", encoding="utf-8")
    (root / "nested" / "inner.txt").write_text("inner", encoding="utf-8")
    (root / "nested" / "deep" / "leaf.txt").write_text("leaf", encoding="utf-8")
    return root


# --------------------------------------------------------------------------- #
# list_files
# --------------------------------------------------------------------------- #


def test_list_files_rejects_unavailable_dataset(dataset_root: Path) -> None:
    """目录不可用的条目不参与浏览。"""
    entry = make_entry(dataset_root, available=False)

    with pytest.raises(ConsoleError, match="not available"):
        dataset_files.list_files(entry)


@pytest.mark.parametrize("depth", [True, False, 1.5, "2", 0, 5])
def test_list_files_rejects_invalid_depth(dataset_root: Path, depth: object) -> None:
    """深度必须是 1–4 的整数；布尔与非整数一律拒绝。"""
    entry = make_entry(dataset_root)

    with pytest.raises(ConsoleError, match="depth"):
        dataset_files.list_files(entry, depth=depth)  # type: ignore[arg-type]


@pytest.mark.parametrize("limit", [True, 1.5, "10", 0, -1])
def test_list_files_rejects_invalid_limit(dataset_root: Path, limit: object) -> None:
    """条数上限必须是非负整数且至少为 1。"""
    entry = make_entry(dataset_root)

    with pytest.raises(ConsoleError, match="limit"):
        dataset_files.list_files(entry, limit=limit)  # type: ignore[arg-type]


def test_list_files_rejects_file_path(dataset_root: Path) -> None:
    """把文件当成目录浏览会被拒绝。"""
    entry = make_entry(dataset_root)

    with pytest.raises(ConsoleError, match="not a directory"):
        dataset_files.list_files(entry, "notes.md")


def test_list_files_walks_nested_directories(dataset_root: Path) -> None:
    """深度 2 会把子目录内容一并列出，但不会继续下钻到第三层。"""
    entry = make_entry(dataset_root)

    body = dataset_files.list_files(entry, depth=2)

    paths = {item["path"] for item in body["items"]}
    assert "nested" in paths
    assert "nested/inner.txt" in paths
    assert "nested/deep" in paths
    assert "nested/deep/leaf.txt" not in paths
    assert body["depth"] == 2
    assert body["skipped"] == 0


def test_list_files_caps_limit_at_hard_maximum(dataset_root: Path) -> None:
    """超过硬上限的 limit 会被收敛，并在响应里如实回显。"""
    entry = make_entry(dataset_root)

    body = dataset_files.list_files(entry, limit=dataset_files.MAX_LIST_ENTRIES * 10)

    assert body["limit"] == dataset_files.MAX_LIST_ENTRIES
    assert body["truncated"] is False


def test_list_files_skips_entries_that_fail_to_resolve(
    dataset_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """解析失败的条目只计数、不回显。"""
    original = Path.resolve

    def fake_resolve(self: Path, *args: object, **kwargs: object) -> Path:
        if self.name == "notes.md":
            raise OSError("cannot resolve")
        return original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "resolve", fake_resolve)
    entry = make_entry(dataset_root)

    body = dataset_files.list_files(entry)

    assert body["skipped"] == 1
    assert "notes.md" not in {item["name"] for item in body["items"]}


def test_list_files_skips_entries_escaping_root(
    dataset_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """解析后越出数据集根目录的条目（符号链接逃逸）只计数、不回显。"""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    original = Path.resolve

    def fake_resolve(self: Path, *args: object, **kwargs: object) -> Path:
        if self.name == "notes.md":
            return outside / "secret.txt"
        return original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "resolve", fake_resolve)
    entry = make_entry(dataset_root)

    body = dataset_files.list_files(entry)

    assert body["skipped"] == 1
    assert all("secret" not in str(item["path"]) for item in body["items"])


def test_list_files_marks_truncation(dataset_root: Path) -> None:
    """条目数超过上限时标记截断。"""
    entry = make_entry(dataset_root)

    body = dataset_files.list_files(entry, limit=2)

    assert body["total"] == 2
    assert body["truncated"] is True


# --------------------------------------------------------------------------- #
# preview：参数与能力校验
# --------------------------------------------------------------------------- #


def test_preview_rejects_unavailable_dataset(dataset_root: Path) -> None:
    """目录不可用的条目不参与预览。"""
    entry = make_entry(dataset_root, available=False)

    with pytest.raises(ConsoleError, match="not available"):
        dataset_files.preview(entry, "notes.md")


@pytest.mark.parametrize("limit", [True, 1.5, "5", 0, dataset_files.MAX_PREVIEW_RECORDS + 1])
def test_preview_rejects_invalid_limit(dataset_root: Path, limit: object) -> None:
    """预览条数上限必须是 1–20 的整数。"""
    entry = make_entry(dataset_root)

    with pytest.raises(ConsoleError, match="limit"):
        dataset_files.preview(entry, "array.json", limit=limit)  # type: ignore[arg-type]


def test_preview_rejects_directory_path(dataset_root: Path) -> None:
    """把目录当成文件预览会被拒绝。"""
    entry = make_entry(dataset_root)

    with pytest.raises(ConsoleError, match="not a file"):
        dataset_files.preview(entry, "nested")


def test_preview_rejects_path_escape(dataset_root: Path) -> None:
    """越出数据集根目录的路径被拒绝。"""
    entry = make_entry(dataset_root)

    with pytest.raises(ConsoleError, match="escapes"):
        dataset_files.preview(entry, "../../etc/passwd")

