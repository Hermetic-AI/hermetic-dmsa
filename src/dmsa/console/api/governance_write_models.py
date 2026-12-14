"""治理写接口的请求模型：遗忘、恢复、仲裁、流程、合并、迁移、写入与运维。

``scope`` 允许是 ``/api/facets`` 给出的 ``user#repo`` 分区键：路由层在调用记忆层
与 stdio MCP 载荷构造器之前统一拆键，响应里回显调用方传入的原值。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

MAX_CHUNK_IDS = 500
MAX_CONTENT_LENGTH = 200_000


class ScopeRequest(BaseModel):
    """写请求基类：作用域与可选仓库子域。"""

    model_config = ConfigDict(extra="forbid")

    scope: str = Field(min_length=1, max_length=200)
    repo: str = Field(default="", max_length=200)


class ForgetRequest(ScopeRequest):
    """遗忘淘汰请求：信任阈值与最短闲置天数。"""

    floor: float = Field(default=0.1, ge=0.0, le=1.0)
    min_age_days: int = Field(default=30, ge=0, le=3650)


class RestoreRequest(ScopeRequest):
    """恢复请求：取消若干条目的淘汰标记。"""

    chunk_ids: list[str] = Field(min_length=1, max_length=MAX_CHUNK_IDS)


class ResolveRequest(ScopeRequest):
    """冲突仲裁请求：冲突 ID 与仲裁结论。"""

    conflict_id: str = Field(min_length=1, max_length=200)
    resolution: str = Field(min_length=1, max_length=50)


class ProcedureRequest(ScopeRequest):
    """流程沉淀请求：幂等键、会话与含显式有序步骤的正文。"""

    request_id: str = Field(min_length=1, max_length=200)
    session_id: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_CONTENT_LENGTH)


class ConsolidateRequest(ScopeRequest):
    """合并请求：最小重复次数与参与切片上限。"""

    min_group: int = Field(default=2, ge=2, le=20)
    limit: int = Field(default=500, ge=1, le=2000)


class TransferRequest(ScopeRequest):
    """迁移请求：来源仓库、目标仓库与参与切片上限。"""

    source_repo: str = Field(default="", max_length=200)
    target_repo: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=500, ge=1, le=2000)


class MemoryRequest(ScopeRequest):
    """单条经验写入请求：幂等键、会话、正文与可选作者。"""

    request_id: str = Field(min_length=1, max_length=200)
    session_id: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=MAX_CONTENT_LENGTH)
    author: str = Field(default="", max_length=200)


class ImportRequest(BaseModel):
    """批量导入请求：records 与 jsonl 二选一，单次上限 500 条。"""

    model_config = ConfigDict(extra="forbid")

    records: list[MemoryRequest] | None = None
    jsonl: str | None = Field(default=None, max_length=4_000_000)


class ScopeDeleteRequest(ScopeRequest):
    """作用域删除请求：confirm 必须与 scope 完全一致。"""

    confirm: str = Field(min_length=1, max_length=200)


class ReindexRequest(ScopeRequest):
    """向量补算与重发布请求。"""

    max_chunks: int = Field(default=0, ge=0, le=100_000)
    embed_batch: int = Field(default=64, ge=1, le=512)
    publish_batch: int = Field(default=256, ge=1, le=4096)


class SnapshotRequest(ScopeRequest):
    """仓库符号快照请求：root 必须落在控制台仓库根之内。"""

    root: str = Field(default=".", max_length=4096)
