"""dmsa-inspect 指标、版本快照、文本/JSON 格式化与 CLI 入口测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dmsa.inspect import (
    inspect_dag,
    inspect_lineage,
    inspect_metrics,
    inspect_node,
    inspect_versions,
)
from dmsa.inspect.cli import to_json, to_text
from dmsa.inspect.main import main as inspect_main
from tests.inspect_fixture import empty_db, populate


@pytest.fixture
def populated_db(tmp_path: Path) -> str:
    """填充一个 SQLite 数据库用于 inspect。"""
    return populate(tmp_path / "test_inspect.sqlite")


# ============================================================================
# inspect_metrics
# ============================================================================


def test_inspect_metrics_returns_counts(populated_db: str) -> None:
    """metrics 返回总梯度数 + token cost。"""
    m = inspect_metrics(populated_db)
    assert m["total_gradients"] == 1
    assert m["token_cost_total"] == 5
    assert m["by_source"]["USER"] == 1


def test_inspect_metrics_recent_gradients(populated_db: str) -> None:
    """recent_gradients 列表。"""
    m = inspect_metrics(populated_db)
    assert len(m["recent_gradients"]) == 1
    assert m["recent_gradients"][0]["llm_used"] == "static"


def test_inspect_metrics_with_since(populated_db: str) -> None:
    """since 过滤生效。"""
    # since 在 gradient 之后 → 0 个
    m = inspect_metrics(populated_db, since=200.0)
    assert m["total_gradients"] == 0


def test_inspect_metrics_no_table_returns_message(tmp_path: Path) -> None:
    """表不存在时返回 message。"""
    m = inspect_metrics(empty_db(tmp_path))
    assert m["total_gradients"] == 0
    assert "message" in m


# ============================================================================
# inspect_versions
# ============================================================================


def test_inspect_versions_returns_list(populated_db: str) -> None:
    """versions 返回快照列表。"""
    v = inspect_versions(populated_db)
    assert v["count"] == 1
    assert v["snapshots"][0]["version_id"] == "snap-1"
    assert v["snapshots"][0]["tag"] == "v0.1"


def test_inspect_versions_empty_db(tmp_path: Path) -> None:
    """空 DB 返回 message。"""
    v = inspect_versions(empty_db(tmp_path))
    assert v["snapshots"] == []


# ============================================================================
# 文本 / JSON 格式化
# ============================================================================


def test_to_text_dag(populated_db: str) -> None:
    """to_text 输出 DAG 概况文本。"""
    d = inspect_dag(populated_db)
    text = to_text(d)
    assert "hermetic-dmsa DAG Inspection" in text
    assert "Nodes:" in text
    assert "Edges:" in text
    assert "TEXT" in text


def test_to_text_metrics(populated_db: str) -> None:
    """to_text 输出 metrics 文本。"""
    m = inspect_metrics(populated_db)
    text = to_text(m)
    assert "Backward Gradient Metrics" in text
    assert "Total gradients:" in text


def test_to_text_node(populated_db: str) -> None:
    """to_text 输出 node 详情文本。"""
    n = inspect_node(populated_db, "node-a")
    text = to_text(n)
    assert "Node Inspection" in text
    assert "node-a" in text
    assert "first memory" in text


def test_to_text_lineage(populated_db: str) -> None:
    """to_text 输出 lineage 树文本。"""
    lineage = inspect_lineage(populated_db, "node-a", depth=2, direction="DOWN")
    text = to_text(lineage)
    assert "Lineage Inspection" in text
    assert "node-a" in text


def test_to_text_versions(populated_db: str) -> None:
    """to_text 输出 versions 文本。"""
    v = inspect_versions(populated_db)
    text = to_text(v)
    assert "Version Snapshots" in text
    assert "snap-1" in text


def test_to_json(populated_db: str) -> None:
    """to_json 输出合法 JSON。"""
    d = inspect_dag(populated_db)
    text = to_json(d)
    parsed = json.loads(text)
    assert parsed["node_count"] == 3


# ============================================================================
# CLI 入口
# ============================================================================


def test_cli_dag(populated_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI dag 子命令。"""
    rc = inspect_main(["--storage", populated_db, "dag"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "DAG Inspection" in captured.out


def test_cli_dag_json(populated_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI dag --json。"""
    rc = inspect_main(["--storage", populated_db, "--json", "dag"])
    assert rc == 0
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert parsed["node_count"] == 3


def test_cli_node(populated_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI node 子命令。"""
    rc = inspect_main(["--storage", populated_db, "node", "--node-id", "node-a"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "node-a" in captured.out


def test_cli_node_not_found(populated_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI node 不存在节点 → 退出码 1。"""
    rc = inspect_main(["--storage", populated_db, "node", "--node-id", "nonexistent"])
    assert rc == 1
    captured = capsys.readouterr()
    assert "error" in captured.err.lower()


def test_cli_lineage(populated_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI lineage 子命令。"""
    rc = inspect_main(["--storage", populated_db, "lineage", "--node-id", "node-a", "--depth", "2"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Lineage" in captured.out


def test_cli_metrics(populated_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI metrics 子命令。"""
    rc = inspect_main(["--storage", populated_db, "metrics"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Backward Gradient" in captured.out


def test_cli_versions(populated_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI versions 子命令。"""
    rc = inspect_main(["--storage", populated_db, "versions"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Version Snapshots" in captured.out


def test_cli_missing_command(populated_db: str) -> None:
    """缺子命令返回 1。"""
    with pytest.raises(SystemExit):
        inspect_main(["--storage", populated_db])


def test_cli_missing_storage() -> None:
    """缺 --storage 返回 1。"""
    with pytest.raises(SystemExit):
        inspect_main(["dag"])
