"""Coding memory 的稠密向量通道校验、持久化与策略权重测试。"""

from __future__ import annotations

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.models import (
    CodingMemoryValidationError,
    DenseScopeTooLargeError,
)
from dmsa.memory.coding.recall import query_vector


class _Embedder:
    """測試用 deterministic dense backend。"""

    fingerprint = "unit-v1"
    dimension = 2

    def embed_batch(self, texts):
        """返回有效的固定向量。"""
        return [[1.0, 0.5] for _ in texts]


def test_query_specific_embedding_is_used_for_dense_search(tmp_path) -> None:
    """存在 embed_query 时检索使用 query 向量, 入库仍使用 document 批量方法。"""

    class AsymmetricEmbedder(_Embedder):
        def __init__(self) -> None:
            self.queries: list[str] = []

        def embed_query(self, text: str) -> list[float]:
            self.queries.append(text)
            return [0.5, 1.0]

    embedder = AsymmetricEmbedder()
    policy = SearchPolicy(exact_weight=0, sparse_weight=0)
    memory = CodingMemory(tmp_path / "asymmetric.db", embedder=embedder, policy=policy)
    memory.add("r", "u", "s", [SourceMessage("user", "document evidence")])
    assert memory.search("query evidence", "u", 1)
    assert embedder.queries == ["query evidence"]
    memory.close()


def test_dense_validation_restart_and_scope_limit(tmp_path) -> None:
    """dense 校验拒绝坏向量, 重启明确无向量并拒绝超限扫描。"""
    memory = CodingMemory(tmp_path / "memory.db", embedder=_Embedder())
    memory.add("r", "u", "s", [SourceMessage("user", "dense evidence")])
    assert memory.search("dense", "u", 1)
    memory.close()
    reopened = CodingMemory(tmp_path / "memory.db", embedder=_Embedder())
    assert reopened.search("dense", "u", 1)  # sparse remains usable after restart
    reopened.add("r2", "u", "s", [SourceMessage("user", "second dense evidence")])
    reopened.policy = SearchPolicy(dense_scan_limit=1)
    with pytest.raises(DenseScopeTooLargeError):
        reopened.search("dense", "u", 1)
    reopened.close()


def test_invalid_embedder_vectors_are_rejected(tmp_path) -> None:
    """零向量或错误维度不能被静默接受。"""

    class BadEmbedder(_Embedder):
        def embed_batch(self, texts):
            """返回无效零向量。"""
            return [[0.0, 0.0] for _ in texts]

    memory = CodingMemory(tmp_path / "memory.db", embedder=BadEmbedder())
    # 无效向量既不能被写进库, 也不能进入检索的稠密通道: 两侧都降级.
    result = memory.add_guarded("r", "u", "s", [SourceMessage("user", "evidence")])
    assert result.degraded == "embedding"
    assert memory.store.revision("u") == 1
    assert memory.store.db.execute("SELECT COUNT(*) FROM vectors").fetchone()[0] == 0
    assert query_vector(BadEmbedder(), "evidence") is None
    assert len(memory.search("evidence", "u", 1)) == 1
    memory.close()


def test_dense_durable_cross_instance_and_model_isolation(tmp_path) -> None:
    """纯 dense 检索可跨实例重开, 不混用其他模型向量。"""
    path = tmp_path / "memory.db"
    dense = SearchPolicy(exact_weight=0, sparse_weight=0)
    writer = CodingMemory(path, embedder=_Embedder(), policy=dense)
    reader = CodingMemory(path, embedder=_Embedder(), policy=dense)
    writer.add("r", "u", "s", [SourceMessage("tool", "durable evidence")])
    assert reader.search("unrelated semantic query", "u", 1)
    writer.close()
    reader.close()
    reopened = CodingMemory(path, embedder=_Embedder(), policy=dense)
    assert reopened.search("unrelated semantic query", "u", 1)
    reopened.close()

    class OtherModel(_Embedder):
        fingerprint = "different-model"

    other = CodingMemory(path, embedder=OtherModel(), policy=dense)
    assert other.search("durable evidence", "u", 1) == []
    other.close()


def test_retry_skips_embedding_and_epoch_survives_delete(tmp_path) -> None:
    """已提交重试不再调用模型, 删除重加不能恢复旧指纹。"""
    embedder = _Embedder()
    memory = CodingMemory(tmp_path / "memory.db", embedder=embedder)
    messages = [SourceMessage("tool", "evidence", timestamp=1234)]
    revision = memory.add("r", "u", "s", messages)
    before = memory.corpus_state(["u"])

    def fail(texts):
        raise AssertionError("retry must not embed")

    embedder.embed_batch = fail
    assert memory.add("r", "u", "s", messages) == revision
    memory.delete_scope("u")
    embedder.embed_batch = _Embedder().embed_batch
    assert memory.add("r", "u", "s", messages) > before.revision
    assert memory.corpus_state(["u"]).fingerprint != before.fingerprint
    memory.close()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True])
def test_invalid_policy_weights(value) -> None:
    """策略拒绝非有限数字与布尔权重。"""
    with pytest.raises(CodingMemoryValidationError):
        SearchPolicy(dense_weight=value)
