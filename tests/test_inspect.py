"""dmsa-inspect 只读连接、DAG 概况、节点与血缘测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from dmsa.errors import LineageNotFoundError, MemoryLayerError
from dmsa.inspect import inspect_dag, inspect_lineage, inspect_node
from dmsa.inspect.cli import open_readonly_db
from tests.inspect_fixture import populate


@pytest.fixture
def populated_db(tmp_path: Path) -> str:
    """填充一个 SQLite 数据库用于 inspect。"""
    return populate(tmp_path / "test_inspect.sqlite")


# ============================================================================
# open_readonly_db
# ============================================================================


def test_open_readonly_db(populated_db: str) -> None:
    """只读连接成功。"""
    conn = open_readonly_db(populated_db)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM memory_nodes")
    assert cursor.fetchone()[0] == 3
    conn.close()


def test_open_readonly_db_in_memory_rejected() -> None:
    """:memory: 不允许 inspect。"""
    with pytest.raises(MemoryLayerError):
        open_readonly_db(":memory:")


def test_open_readonly_db_nonexistent_raises() -> None:
    """不存在的路径抛错。"""
    with pytest.raises(MemoryLayerError):
        open_readonly_db("/nonexistent/path/to/db.sqlite")


# ============================================================================
# inspect_dag
# ============================================================================


def test_inspect_dag_returns_counts(populated_db: str) -> None:
    """DAG 概况返回正确计数。"""
    d = inspect_dag(populated_db)
    assert d["node_count"] == 3
    assert d["edge_count"] == 1
    assert d["node_types"]["TEXT"] == 3
    assert d["status_counts"]["ACTIVE"] == 2
    assert d["status_counts"]["TOMBSTONED"] == 1


def test_inspect_dag_returns_top_tags(populated_db: str) -> None:
    """top_tags 按计数排序。"""
    d = inspect_dag(populated_db)
    tag_dict = dict(d["top_tags"])
    assert "user_pref" in tag_dict
    assert tag_dict["user_pref"] == 1


def test_inspect_dag_returns_creator_agents(populated_db: str) -> None:
    """creator_agents 列出 top 10。"""
    d = inspect_dag(populated_db)
    agents = dict(d["creator_agents"])
    assert "agent1" in agents
    assert agents["agent1"] == 2


def test_inspect_dag_returns_time_range(populated_db: str) -> None:
    """first_node_at / last_node_at 正确。"""
    d = inspect_dag(populated_db)
    assert d["first_node_at"] == 100.0
    assert d["last_node_at"] == 120.0


# ============================================================================
# inspect_node
# ============================================================================


def test_inspect_node_basic(populated_db: str) -> None:
    """查询单个节点返回完整信息。"""
    n = inspect_node(populated_db, "node-a")
    assert n["id"] == "node-a"
    assert n["content"] == "first memory"
    assert n["importance"] == 0.9
    assert "user_pref" in n["tags"]


def test_inspect_node_includes_creator_prompt(populated_db: str) -> None:
    """creator_prompt 关联数据包含。"""
    n = inspect_node(populated_db, "node-a")
    assert "creator_prompt" in n
    assert n["creator_prompt"]["model_name"] == "gpt-4o"
    assert n["creator_prompt"]["system_prompt"] == "you are a helper"


def test_inspect_node_includes_edges(populated_db: str) -> None:
    """parents / children edges 列出。"""
    n = inspect_node(populated_db, "node-a")
    assert len(n["parents_edges"]) == 0
    assert len(n["children_edges"]) == 1


def test_inspect_node_includes_recent_gradients(populated_db: str) -> None:
    """recent_gradients 列出最近的 backward gradients。"""
    n = inspect_node(populated_db, "node-a")
    assert len(n["recent_gradients"]) >= 1
    assert n["recent_gradients"][0]["feedback_source"] == "USER"


def test_inspect_node_not_found_raises(populated_db: str) -> None:
    """不存在节点抛 :class:`LineageNotFoundError`。"""
    with pytest.raises(LineageNotFoundError):
        inspect_node(populated_db, "nonexistent")


# ============================================================================
# inspect_lineage
# ============================================================================


def test_inspect_lineage_down(populated_db: str) -> None:
    """lineage DOWN 找到子节点。"""
    result = inspect_lineage(populated_db, "node-a", depth=2, direction="DOWN")
    assert result["root_id"] == "node-a"
    assert result["visited_count"] >= 2
    # 第一层应有 node-b
    ids = [n["id"] for n in result["tree"][0]["children"]]
    assert "node-b" in ids


def test_inspect_lineage_up(populated_db: str) -> None:
    """lineage UP 找到父节点。"""
    result = inspect_lineage(populated_db, "node-b", depth=2, direction="UP")
    parents = result["tree"][0]["parents"]
    parent_ids = [p["id"] for p in parents]
    assert "node-a" in parent_ids


def test_inspect_lineage_both(populated_db: str) -> None:
    """lineage BOTH 同时走两个方向。"""
    result = inspect_lineage(populated_db, "node-b", depth=2, direction="BOTH")
    # 应同时有 parents 和 children 字段
    assert "parents" in result["tree"][0]
    assert "children" in result["tree"][0]


def test_inspect_lineage_empty_tree(populated_db: str) -> None:
    """root 节点被列出但 children/parents 为空。"""
    result = inspect_lineage(populated_db, "node-c", depth=2, direction="UP")
    # node-c 是 leaf，没有 parents
    assert len(result["tree"]) == 1
    assert result["tree"][0]["id"] == "node-c"
    assert result["tree"][0]["parents"] == []
    assert result["tree"][0]["children"] == []
