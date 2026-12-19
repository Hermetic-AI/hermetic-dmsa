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
from dmsa.memory.coding.adaptive import AdaptiveSchema
from dmsa.memory.coding.adaptive_ollama import local_extractor
from dmsa.memory.coding.dispatch_branches import read_dispatch_branches
from dmsa.memory.coding.dispatch_read import read_dispatch
from dmsa.memory.coding.source_read import SourceRead, SourceReader
from dmsa.memory.coding.trials import retrieval_trial
from dmsa.memory.conditional.ledger import DomainMemory
from dmsa.memory.conditional.local import local_condition_writer
from dmsa.memory.conditional.types import (
    Answer,
    Change,
    DomainField,
    Fact,
    Grant,
    Interval,
    Plan,
    Probe,
)
from dmsa.memory.kernel.features import (
    FeatureFlags,
    load_features,
    load_policy,
    with_features,
)
from dmsa.memory.kernel.search_trace import capture as capture_search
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
    "AdaptiveSchema",
    "Answer",
    "AsOf",
    "Change",
    "CodingMemory",
    "CodingMemoryConflictError",
    "CodingMemoryError",
    "CodingMemoryValidationError",
    "ConflictResolution",
    "ConsolidationRecord",
    "ConsolidationReport",
    "CorpusState",
    "DenseScopeTooLargeError",
    "DomainField",
    "DomainMemory",
    "Fact",
    "FeatureFlags",
    "Generalization",
    "Grant",
    "HybridItem",
    "HybridPolicy",
    "HybridResult",
    "ImagePart",
    "Interval",
    "InvariantBaseline",
    "LineageDirection",
    "LineageQuery",
    "MemoryLayer",
    "Plan",
    "Probe",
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
    "capture_search",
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
    "local_condition_writer",
    "local_extractor",
    "read_dispatch",
    "read_dispatch_branches",
    "resolve_support",
    "retrieval_trial",
    "scope_key",
    "snapshot_witnesses",
    "team_scope",
    "to_dict",
    "with_features",
]
