"""sidecar 读取容错：summary / meta 缺失或损坏时回落，非法行条目被跳过。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from dmsa.console.services import eval_sidecar
from tests.test_console_eval_sidecar import _coding, _write, indexed

__all__ = ["indexed"]


def test_read_summary_tolerates_missing_and_broken_rows(indexed: Path) -> None:
    """summary 表缺失或内容损坏时返回 None，由调用方回落到解析路径。"""
    artifact = _write(indexed, "run.json", _coding(rows=3))
    sidecar = eval_sidecar.build(artifact, {"run_id": "run"}, [], "synthetic_proxy_not_official")
    assert sidecar is not None

    connection = sqlite3.connect(str(sidecar))
    connection.execute("DELETE FROM summary")
    connection.commit()
    connection.close()
    assert eval_sidecar.read_summary(sidecar) is None

    connection = sqlite3.connect(str(sidecar))
    connection.execute("INSERT INTO summary (payload) VALUES ('not json')")
    connection.commit()
    connection.close()
    assert eval_sidecar.read_summary(sidecar) is None


def test_read_evaluation_type_tolerates_missing_meta(indexed: Path) -> None:
    """meta 缺少评测类型或文件损坏时返回 unknown。"""
    artifact = _write(indexed, "run.json", _coding(rows=3))
    sidecar = eval_sidecar.build(artifact, {"run_id": "run"}, [], "")
    assert sidecar is not None
    assert eval_sidecar.read_evaluation_type(sidecar) == "unknown"

    sidecar.write_bytes(b"not a sqlite database")
    assert eval_sidecar.read_evaluation_type(sidecar) == "unknown"
    assert eval_sidecar.read_summary(sidecar) is None
    assert eval_sidecar.is_fresh(sidecar, artifact) is False


def test_iter_rows_skips_malformed_entries(indexed: Path) -> None:
    """sidecar 里形状非法的条目被跳过，不影响其余行。"""
    artifact = _write(indexed, "run.json", _coding(rows=2))
    sidecar = eval_sidecar.build(
        artifact,
        {"run_id": "run"},
        [("low", {"task_id": "t0"}), ("low", {"task_id": "t1"})],
        "synthetic_proxy_not_official",
    )
    assert sidecar is not None
    connection = sqlite3.connect(str(sidecar))
    connection.execute("UPDATE rows SET payload = '[]' WHERE idx = 0")
    connection.commit()
    connection.close()

    assert [row["task_id"] for _, row in eval_sidecar.iter_rows(sidecar)] == ["t1"]
