"""大产物 sqlite sidecar 索引：惰性建立、原子替换、失效重建与不可写回落。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.pagination import PageParams
from dmsa.console.services import eval_artifact, eval_sidecar
from dmsa.console.services.eval_index import ResultIndex
from dmsa.errors import ConsoleError


def _coding(rows: int = 40, **extra: Any) -> dict[str, Any]:
    """构造 coding 形状产物。"""
    payload: dict[str, Any] = {
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "run_metadata": {"git_commit": "abc123"},
        "metrics": {"evidence_recall": 0.5, "ndcg": 0.4},
        "metrics_by_arm_and_noise": {"no_memory": {"low": {"evidence_recall": 0.5}}},
        "noise_levels": {
            "low": [
                {
                    "task_id": f"t{index:04d}",
                    "arm": "no_memory" if index % 2 else "sparse",
                    "kind": "bug" if index % 2 else "feature",
                }
                for index in range(rows)
            ]
        },
    }
    payload.update(extra)
    return payload


def _write(root: Path, name: str, payload: dict[str, Any]) -> Path:
    """写入一个产物文件。"""
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.fixture
def indexed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """把阈值降到 1 字节，让任意产物都走 sidecar 路径。"""
    monkeypatch.setattr(eval_sidecar, "SIZE_THRESHOLD", 1)
    return tmp_path


def _table(path: Path, statement: str) -> list[tuple[Any, ...]]:
    """执行只读查询并返回全部行。"""
    connection = sqlite3.connect(str(path))
    try:
        return list(connection.execute(statement))
    finally:
        connection.close()


def test_sidecar_built_on_first_rows_access(indexed: Path) -> None:
    """首次读取行时惰性建立 sidecar，文件名紧跟产物名。"""
    artifact = _write(indexed, "run.json", _coding())
    sidecar = eval_sidecar.sidecar_path(artifact)
    assert not sidecar.exists()

    source, declared = ResultIndex(indexed).rows("run")

    assert sidecar.name == "run.json.console-index.sqlite"
    assert sidecar.is_file()
    assert declared == "synthetic_proxy_not_official"
    assert len(list(source)) == 40


def test_sidecar_schema_tables_and_meta(indexed: Path) -> None:
    """sidecar 含 meta / rows / summary 三张表，内容与源文件一致。"""
    artifact = _write(indexed, "run.json", _coding(rows=6))
    ResultIndex(indexed).summary("run")
    sidecar = eval_sidecar.sidecar_path(artifact)

    meta = dict(_table(sidecar, "SELECT key, value FROM meta"))
    rows = _table(sidecar, "SELECT idx, payload FROM rows ORDER BY idx")
    summary = _table(sidecar, "SELECT payload FROM summary")

    stat = artifact.stat()
    assert meta["source_size"] == str(stat.st_size)
    assert meta["source_mtime_ns"] == str(stat.st_mtime_ns)
    assert meta["schema_version"] == eval_sidecar.SCHEMA_VERSION
    assert meta["evaluation_type"] == "synthetic_proxy_not_official"
    assert [index for index, _ in rows] == list(range(6))
    first = json.loads(rows[0][1])
    assert first["level"] == "low"
    assert first["row"]["task_id"] == "t0000"
    assert len(summary) == 1
    assert json.loads(summary[0][0])["run_id"] == "run"


def test_sidecar_reused_without_reparsing_payload(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """sidecar 命中时不再解析源产物，摘要与行都来自 sqlite。"""
    _write(indexed, "run.json", _coding())
    ResultIndex(indexed).summary("run")

    def _boom(self: Any, ref: Any) -> dict[str, Any]:
        raise AssertionError("payload must not be re-parsed")

    monkeypatch.setattr(ResultIndex, "_read", _boom)
    index = ResultIndex(indexed)

    summary = index.summary("run")
    source, declared = index.rows("run")

    assert summary["row_count"] == 40
    assert declared == "synthetic_proxy_not_official"
    assert len(list(source)) == 40


def test_sidecar_rebuilt_when_source_changes(indexed: Path) -> None:
    """源文件体积或 mtime 变化后 sidecar 失效并重建。"""
    artifact = _write(indexed, "run.json", _coding(rows=4))
    assert len(list(ResultIndex(indexed).rows("run")[0])) == 4

    _write(indexed, "run.json", _coding(rows=9))
    source, _ = ResultIndex(indexed).rows("run")

    assert len(list(source)) == 9
    meta = dict(_table(eval_sidecar.sidecar_path(artifact), "SELECT key, value FROM meta"))
    assert meta["source_size"] == str(artifact.stat().st_size)


def test_sidecar_rebuilt_when_schema_version_changes(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """schema 版本升级后旧 sidecar 一律重建。"""
    artifact = _write(indexed, "run.json", _coding(rows=3))
    ResultIndex(indexed).summary("run")
    monkeypatch.setattr(eval_sidecar, "SCHEMA_VERSION", "2")

    ResultIndex(indexed).summary("run")

    meta = dict(_table(eval_sidecar.sidecar_path(artifact), "SELECT key, value FROM meta"))
    assert meta["schema_version"] == "2"


def test_sidecar_rebuilt_when_file_is_corrupt(indexed: Path) -> None:
    """损坏的 sidecar 视为过期，重建后读取恢复正常。"""
    artifact = _write(indexed, "run.json", _coding(rows=5))
    eval_sidecar.sidecar_path(artifact).write_bytes(b"not a sqlite database")

    source, declared = ResultIndex(indexed).rows("run")

    assert len(list(source)) == 5
    assert declared == "synthetic_proxy_not_official"


def test_sidecar_falls_back_when_directory_unwritable(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """目录不可写时回落到内存解析路径，接口行为不变。"""
    artifact = _write(indexed, "run.json", _coding(rows=7))

    def _denied(*args: Any, **kwargs: Any) -> Any:
        raise PermissionError("read-only file system")

    monkeypatch.setattr(eval_sidecar.tempfile, "mkstemp", _denied)
    index = ResultIndex(indexed)

    summary = index.summary("run")
    source, declared = index.rows("run")

    assert summary["row_count"] == 7
    assert declared == "synthetic_proxy_not_official"
    assert len(list(source)) == 7
    assert not eval_sidecar.sidecar_path(artifact).exists()
    assert list(indexed.glob("*.tmp")) == []


def test_sidecar_cleans_temp_file_when_replace_fails(
    indexed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """原子替换失败时清理临时文件并回落。"""
    artifact = _write(indexed, "run.json", _coding(rows=7))

    def _denied(*args: Any, **kwargs: Any) -> Any:
        raise OSError("replace failed")

    monkeypatch.setattr(eval_sidecar.os, "replace", _denied)

    source, _ = ResultIndex(indexed).rows("run")

    assert len(list(source)) == 7
    assert not eval_sidecar.sidecar_path(artifact).exists()
    assert list(indexed.glob("*.tmp")) == []


def test_sidecar_is_never_indexed_as_run(indexed: Path) -> None:
    """sidecar 文件永远不会被当成一次运行。"""
    _write(indexed, "run.json", _coding(rows=3))
    index = ResultIndex(indexed)
    index.summary("run")

    assert [ref.run_id for ref in index.refs()] == ["run"]
    assert [summary["run_id"] for summary in index.runs()] == ["run"]


def test_sidecar_and_memory_paths_agree(indexed: Path) -> None:
    """sidecar 分页与内存分页返回完全一致的信封。"""
    payload = _coding(rows=30)
    _write(indexed, "run.json", payload)
    index = ResultIndex(indexed)
    cases = [
        ("", "", "", "", PageParams(1, 40)),
        ("", "", "", "", PageParams(2, 10)),
        ("sparse", "feature", "low", "", PageParams(1, 5)),
        ("no_memory", "", "low", "", PageParams(3, 4)),
        ("", "bug", "high", "", PageParams(1, 40)),
    ]
    for arm, kind, noise, question_type, params in cases:
        memory = eval_artifact.rows_page(payload, arm, kind, noise, params, question_type)
        sidecar = eval_artifact.rows_page_indexed(
            index, "run", arm, kind, noise, params, question_type
        )
        assert sidecar == memory


def test_small_artifact_skips_sidecar(tmp_path: Path) -> None:
    """低于默认阈值的产物不建 sidecar。"""
    artifact = _write(tmp_path, "run.json", _coding(rows=3))

    source, _ = ResultIndex(tmp_path).rows("run")

    assert len(list(source)) == 3
    assert not eval_sidecar.sidecar_path(artifact).exists()
    assert not eval_sidecar.is_eligible(artifact.stat().st_size)


def test_sidecar_builds_at_default_threshold(tmp_path: Path) -> None:
    """达到默认 256 KB 阈值的产物会建立 sidecar。"""
    padding = ["evidence-identifier-padding-0000"] * 40
    payload = _coding(rows=3000)
    payload["noise_levels"] = {
        "low": [{"task_id": f"task-{index:05d}", "evidence_ids": padding} for index in range(3000)]
    }
    artifact = _write(tmp_path, "large.json", payload)
    assert artifact.stat().st_size >= eval_sidecar.SIZE_THRESHOLD

    source, _ = ResultIndex(tmp_path).rows("large")

    assert eval_sidecar.sidecar_path(artifact).is_file()
    assert len(list(source)) == 3000


def test_sidecar_skipped_for_unparsable_source(indexed: Path) -> None:
    """源产物无法解析时不建 sidecar，摘要与行都按原路径报错。"""
    artifact = _write(indexed, "broken.json", _coding(rows=2))
    artifact.write_text("{not json", encoding="utf-8")
    index = ResultIndex(indexed)

    with pytest.raises(ConsoleError, match="not a recognizable"):
        index.summary("broken")
    with pytest.raises(ConsoleError, match="cannot parse artifact"):
        index.rows("broken")
    assert not eval_sidecar.sidecar_path(artifact).exists()


def test_sidecar_skipped_for_non_artifact(indexed: Path) -> None:
    """没有任何评测字段的 JSON 不建 sidecar。"""
    artifact = _write(indexed, "notes.json", {"hello": "world"})

    with pytest.raises(ConsoleError, match="not a recognizable"):
        ResultIndex(indexed).summary("notes")
    assert not eval_sidecar.sidecar_path(artifact).exists()


def test_summary_falls_back_when_sidecar_summary_missing(indexed: Path) -> None:
    """sidecar 缺少 summary 行时回落到解析源产物。"""
    artifact = _write(indexed, "run.json", _coding(rows=3))
    sidecar = eval_sidecar.build(artifact, {"run_id": "run"}, [], "synthetic_proxy")
    assert sidecar is not None
    connection = sqlite3.connect(str(sidecar))
    connection.execute("DELETE FROM summary")
    connection.commit()
    connection.close()

    summary = ResultIndex(indexed).summary("run")

    assert summary["row_count"] == 3
    assert summary["run_id"] == "run"
