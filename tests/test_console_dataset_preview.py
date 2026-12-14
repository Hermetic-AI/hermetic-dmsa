"""数据集文件预览的体积、后缀与内容分支。

与 :mod:`tests.test_console_dataset_files` 共用 ``dataset_root`` 夹具与
``make_entry`` 构造器，覆盖 list_files 与参数校验之外的预览分支。
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from dmsa.console.services import dataset_files
from dmsa.errors import ConsoleError
from tests.test_console_dataset_files import dataset_root, make_entry

__all__ = ["dataset_root"]


# --------------------------------------------------------------------------- #
# preview：体积、后缀与内容分支
# --------------------------------------------------------------------------- #


def test_preview_allows_file_at_exact_size_limit(
    dataset_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """恰好等于上限的文件仍然解析；超过一个字节才拒绝。"""
    monkeypatch.setattr(dataset_files, "MAX_PREVIEW_BYTES", 8)
    entry = make_entry(dataset_root)
    (dataset_root / "tiny.json").write_text("[]", encoding="utf-8")

    assert dataset_files.preview(entry, "tiny.json")["preview"] is True
    assert dataset_files.preview(entry, "array.json")["preview"] is False


def test_preview_refuses_binary_suffix(dataset_root: Path) -> None:
    """二进制后缀只回元数据与本地读取提示。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "blob.parquet")

    assert body["preview"] is False
    assert ".parquet" in body["reason"]
    assert body["cli_hint"] == dataset_files.CLI_HINT


def test_preview_refuses_unsupported_suffix(dataset_root: Path) -> None:
    """既不是文本也不是已知结构化格式的后缀一律拒绝。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "unknown.xyz")

    assert body["preview"] is False
    assert body["reason"] == "unsupported file type"
    assert body["suffix"] == ".xyz"


def test_preview_returns_text_snippet(dataset_root: Path) -> None:
    """纯文本后缀回显开头片段。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "notes.md")

    assert body["kind"] == "text"
    assert body["text"].startswith("# notes")
    assert body["truncated"] is False


def test_preview_truncates_long_text(dataset_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """超过片段上限的文本被截断并标记。"""
    monkeypatch.setattr(dataset_files, "MAX_TEXT_CHARS", 1)
    entry = make_entry(dataset_root)
    (dataset_root / "long.txt").write_text("x" * 50, encoding="utf-8")

    body = dataset_files.preview(entry, "long.txt")

    assert body["truncated"] is True
    assert len(body["text"]) == 10


def test_preview_text_read_failure_raises_console_error(
    dataset_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """文本读取失败上抛 ConsoleError，而不是泄露底层异常。"""
    entry = make_entry(dataset_root)

    def boom(self: Path, *args: object, **kwargs: object) -> str:
        raise OSError("cannot read")

    monkeypatch.setattr(Path, "read_text", boom)

    with pytest.raises(ConsoleError, match=r"cannot read notes\.md"):
        dataset_files.preview(entry, "notes.md")


def test_preview_refuses_invalid_json(dataset_root: Path) -> None:
    """无法解析的 JSON 只回拒绝原因。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "broken.json")

    assert body["preview"] is False
    assert body["reason"].startswith("invalid JSON")


def test_preview_returns_object_payload_with_keys(dataset_root: Path) -> None:
    """对象根的 JSON 额外回显排序后的键名。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "object.json")

    assert body["kind"] == "object"
    assert body["records"][0]["keys"] == ["a", "b"]
    assert body["record_count"] == 1


def test_preview_refuses_scalar_json_root(dataset_root: Path) -> None:
    """既不是对象也不是数组的 JSON 根被拒绝。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "scalar.json")

    assert body["preview"] is False
    assert body["reason"] == "JSON root is neither an object nor an array"


def test_preview_jsonl_skips_blank_and_reports_invalid_lines(dataset_root: Path) -> None:
    """JSONL 跳过空行，非法行保留为错误占位，总数如实统计。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "lines.jsonl")

    assert body["kind"] == "jsonl"
    assert body["record_count"] == 3
    assert body["records"][-1] == {"error": "line is not valid JSON"}


def test_preview_jsonl_respects_limit_and_counts_all(dataset_root: Path) -> None:
    """达到条数上限后不再回显，但总数仍然完整。"""
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "lines.jsonl", limit=1)

    assert len(body["records"]) == 1
    assert body["record_count"] == 3
    assert body["truncated"] is True


def test_preview_jsonl_read_failure_raises_console_error(
    dataset_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSONL 打开失败上抛 ConsoleError。"""
    entry = make_entry(dataset_root)

    def boom(self: Path, *args: object, **kwargs: object) -> object:
        raise OSError("cannot open")

    monkeypatch.setattr(Path, "open", boom)

    with pytest.raises(ConsoleError, match=r"cannot read lines\.jsonl"):
        dataset_files.preview(entry, "lines.jsonl")


def test_preview_csv_respects_limit(dataset_root: Path) -> None:
    """CSV 只回显前若干行，并保留表头。

    注意：``_csv_preview`` 在达到 limit 时 break，``record_count`` 因此等于 limit，
    ``truncated`` 永远是 False——CSV 预览不会告诉前端「还有更多行」。
    """
    entry = make_entry(dataset_root)

    body = dataset_files.preview(entry, "rows.csv", limit=2)

    assert body["columns"] == ["id", "text"]
    assert body["records"] == [["1", "a"], ["2", "b"]]
    assert body["record_count"] == 2
    assert body["truncated"] is False


def test_preview_csv_parse_failure_raises_console_error(
    dataset_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CSV 解析失败上抛 ConsoleError。"""
    entry = make_entry(dataset_root)

    def boom(*args: object, **kwargs: object) -> object:
        raise csv.Error("line contains NUL")

    monkeypatch.setattr("csv.reader", boom)

    with pytest.raises(ConsoleError, match=r"cannot read rows\.csv"):
        dataset_files.preview(entry, "rows.csv")


def test_preview_csv_without_header_returns_empty_columns(dataset_root: Path) -> None:
    """空 CSV 没有表头也没有行。"""
    entry = make_entry(dataset_root)
    (dataset_root / "empty.csv").write_text("", encoding="utf-8")

    body = dataset_files.preview(entry, "empty.csv")

    assert body["columns"] == []
    assert body["records"] == []
    assert body["truncated"] is False


def test_shrink_truncates_deep_and_exotic_values() -> None:
    """预览值在第 5 层被截断，序列折叠，未知类型退化为字符串。"""
    deep = {"a": {"b": {"c": {"d": {"e": 1}}}}}
    collapsed = dataset_files._shrink(deep)

    assert collapsed["a"]["b"]["c"]["d"] == "..."
    assert dataset_files._shrink({"list": [1, 2]})["list"] == [1, 2]
    assert dataset_files._shrink({"set": {1, 2}})["set"] == "{1, 2}"
    assert dataset_files._shrink("y" * 1000) == "y" * dataset_files.MAX_TEXT_CHARS
