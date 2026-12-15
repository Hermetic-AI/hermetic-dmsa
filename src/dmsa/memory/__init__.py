"""L1 记忆层(封装 PMD skeleton).

提供对 pmd.ProvenanceDAG 的薄封装:

- :class:`MemoryLayer` — 主入口
- :class:`LineageQuery` — 构造 lineage 查询
- :func:`create_prompt_context` — PromptContext 工厂
- :func:`to_dict` / :func:`from_dict` — JSON 序列化

所有依赖规则: 本层只 import ``pmd``, 不 import L2/L3/L4.
"""

from __future__ import annotations

from dmsa.memory.adapters.dispatch_build import dispatch_receipts
from dmsa.memory.adapters.invariant import (
    InvariantBaseline,
    invariant_baseline,
    invariant_delta,
    invariant_witness,
)
from dmsa.memory.adapters.invariant_examples import invariant_examples
from dmsa.memory.adapters.source_witness import snapshot_witnesses
from dmsa.memory.coding import (
    DEGRADED_EMBEDDING,
    DEGRADED_VECTOR_INDEX,
    AsOf,
    CodingMemory,
    CodingMemoryConflictError,
    CodingMemoryError,
    CodingMemoryValidationError,
    ConflictResolution,
    ConsolidationRecord,
    ConsolidationReport,
    CorpusState,
    DenseScopeTooLargeError,
    Generalization,
    HybridItem,
    HybridPolicy,
    HybridResult,
    ImagePart,
    Procedure,
    ProcedureMatch,
    QdrantVectorIndex,
    RecallExplanation,
    RecallItem,
    RecallRound,
    ReindexReport,
    RuleGroup,
    SearchHit,
    SearchPolicy,
    SourceMessage,
    TemporalResult,
    TransferRecord,
    TransferReport,
    VectorIndex,
    WriteConflict,
    apply_verdict,
    decode_image,
    ensure_stats_table,
    estimate_tokens,
    scope_key,
    team_scope,
)
from dmsa.memory.coding.dispatch_branches import read_dispatch_branches
from dmsa.memory.coding.dispatch_read import read_dispatch
from dmsa.memory.coding.source_read import SourceRead, SourceReader
from dmsa.memory.kernel.features import (
    FeatureFlags,
    load_features,
    load_policy,
    with_features,
)
from dmsa.memory.kernel.support_nodes import Node as SupportNode
from dmsa.memory.kernel.support_nodes import SupportError
from dmsa.memory.kernel.support_state import (
    SupportContext,
    SupportState,
    SupportVerdict,
    resolve_support,
)
from dmsa.memory.layer import MemoryLayer
from dmsa.memory.lineage_query import LineageDirection, LineageQuery
from dmsa.memory.prompt_context import (
    PromptContext,
    create_prompt_context,
)
from dmsa.memory.serialization import from_dict, to_dict

__all__ = [
    "DEGRADED_EMBEDDING",
    "DEGRADED_VECTOR_INDEX",
    "AsOf",
    "CodingMemory",
    "CodingMemoryConflictError",
    "CodingMemoryError",
    "CodingMemoryValidationError",
    "ConflictResolution",
    "ConsolidationRecord",
    "ConsolidationReport",
    "CorpusState",
    "DenseScopeTooLargeError",
    "FeatureFlags",
    "Generalization",
    "HybridItem",
    "HybridPolicy",
    "HybridResult",
    "ImagePart",
    "InvariantBaseline",
    "LineageDirection",
    "LineageQuery",
    "MemoryLayer",
    "Procedure",
    "ProcedureMatch",
    "PromptContext",
    "QdrantVectorIndex",
    "RecallExplanation",
    "RecallItem",
    "RecallRound",
    "ReindexReport",
    "RuleGroup",
    "SearchHit",
    "SearchPolicy",
    "SourceMessage",
    "SourceRead",
    "SourceReader",
    "SupportContext",
    "SupportError",
    "SupportNode",
    "SupportState",
    "SupportVerdict",
    "TemporalResult",
    "TransferRecord",
    "TransferReport",
    "VectorIndex",
    "WriteConflict",
    "apply_verdict",
    "create_prompt_context",
    "decode_image",
    "dispatch_receipts",
    "ensure_stats_table",
    "estimate_tokens",
    "from_dict",
    "invariant_baseline",
    "invariant_delta",
    "invariant_examples",
    "invariant_witness",
    "load_features",
    "load_policy",
    "read_dispatch",
    "read_dispatch_branches",
    "resolve_support",
    "scope_key",
    "snapshot_witnesses",
    "team_scope",
    "to_dict",
    "with_features",
]
