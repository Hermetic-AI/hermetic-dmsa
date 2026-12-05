"""dmsa-inspect 测试共用的 SQLite 夹具（建表 + 填充）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_nodes (
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL DEFAULT 1,
    content TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'TEXT',
    embedding BLOB,
    embedding_model TEXT,
    structured_payload TEXT,
    creator_prompt_id TEXT NOT NULL,
    creator_agent_id TEXT NOT NULL,
    creation_context TEXT NOT NULL DEFAULT '{}',
    requires_grad INTEGER NOT NULL DEFAULT 0,
    grad_learning_rate REAL NOT NULL DEFAULT 0.0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_accessed_at REAL NOT NULL,
    access_count INTEGER NOT NULL DEFAULT 0,
    ttl REAL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    checkpoint_id TEXT,
    lineage_depth INTEGER NOT NULL DEFAULT 0,
    importance REAL NOT NULL DEFAULT 0.5,
    tags TEXT NOT NULL DEFAULT '[]',
    accumulated_feedback TEXT NOT NULL DEFAULT '',
    feedback_count INTEGER NOT NULL DEFAULT 0,
    last_feedback_at REAL
);
CREATE TABLE IF NOT EXISTS creator_edges (
    from_node_id TEXT NOT NULL,
    to_node_id TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    confidence REAL NOT NULL DEFAULT 1.0,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    feedback_text TEXT NOT NULL DEFAULT '',
    feedback_token_cost INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (from_node_id, to_node_id, edge_type)
);
CREATE TABLE IF NOT EXISTS prompt_contexts (
    prompt_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    parent_prompt_id TEXT,
    system_prompt TEXT NOT NULL DEFAULT '',
    user_prompt TEXT NOT NULL DEFAULT '',
    llm_response TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    temperature REAL NOT NULL DEFAULT 0.0,
    request_timestamp REAL NOT NULL,
    response_timestamp REAL,
    token_usage TEXT NOT NULL DEFAULT '{}',
    success INTEGER NOT NULL DEFAULT 1,
    error TEXT,
    tool_calls TEXT NOT NULL DEFAULT '[]',
    retrieved_memory_ids TEXT NOT NULL DEFAULT '[]',
    few_shot_memory_ids TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS backward_gradients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ancestor_node_id TEXT NOT NULL,
    descendant_node_id TEXT NOT NULL,
    edge_id TEXT NOT NULL,
    gradient_text TEXT NOT NULL,
    llm_used TEXT NOT NULL,
    token_cost INTEGER NOT NULL,
    feedback_source TEXT NOT NULL,
    severity REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS version_snapshots (
    version_id TEXT PRIMARY KEY,
    parent_version_id TEXT,
    created_at REAL NOT NULL,
    dag_state_ref TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tag TEXT,
    node_count INTEGER NOT NULL DEFAULT 0,
    edge_count INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL DEFAULT ''
);
"""

NODES = [
    (
        "node-a",
        1,
        "first memory",
        "TEXT",
        "p1",
        "agent1",
        "{}",
        0,
        0.0,
        100.0,
        100.0,
        100.0,
        "ACTIVE",
        0.9,
        '["user_pref","important"]',
    ),
    (
        "node-b",
        1,
        "second memory",
        "TEXT",
        "p2",
        "agent1",
        "{}",
        1,
        0.1,
        110.0,
        110.0,
        110.0,
        "ACTIVE",
        0.5,
        '["derived"]',
    ),
    (
        "node-c",
        1,
        "third memory",
        "TEXT",
        "p3",
        "agent2",
        "{}",
        0,
        0.0,
        120.0,
        120.0,
        120.0,
        "TOMBSTONED",
        0.2,
        "[]",
    ),
]


def populate(db_path: Path) -> str:
    """建表并写入 3 节点 / 1 边 / 1 prompt / 1 梯度 / 1 快照。

    inspect 用只读连接，populate 需要可写，因此用普通连接手动建表，
    避免依赖 PMD store 的 WAL 行为。
    """
    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()
    cursor.executescript(SCHEMA)
    cursor.executemany(
        """
        INSERT INTO memory_nodes (
            id, version, content, content_type, creator_prompt_id,
            creator_agent_id, creation_context, requires_grad, grad_learning_rate,
            created_at, updated_at, last_accessed_at, status, importance, tags
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        NODES,
    )
    cursor.execute(
        "INSERT INTO creator_edges VALUES (?, ?, ?, 1.0, 1.0, '{}', 100.0, '', 0)",
        ("node-a", "node-b", "DERIVED_FROM"),
    )
    cursor.execute(
        "INSERT INTO prompt_contexts VALUES "
        "(?, ?, NULL, ?, ?, '', 'gpt-4o', 0.7, 100.0, NULL, '{}', 1, NULL, '[]', '[]', '[]')",
        ("p1", "agent1", "you are a helper", "hello"),
    )
    cursor.execute(
        "INSERT INTO backward_gradients (ancestor_node_id, descendant_node_id, "
        "edge_id, gradient_text, llm_used, token_cost, feedback_source, severity, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "node-a",
            "node-b",
            "(node-a,node-b,DERIVED_FROM)",
            "be more verbose",
            "static",
            5,
            "USER",
            0.8,
            150.0,
        ),
    )
    cursor.execute(
        "INSERT INTO version_snapshots VALUES "
        "(?, NULL, 120.0, 'hash-abc', 'test snapshot', 'v0.1', 3, 1, 'sha256-xyz')",
        ("snap-1",),
    )
    conn.commit()
    conn.close()
    return str(db_path)


def empty_db(tmp_path: Path) -> str:
    """只创建空文件（无任何表）的数据库路径。"""
    db_path = tmp_path / "empty.sqlite"
    conn = sqlite3.connect(str(db_path))
    conn.close()
    return str(db_path)
