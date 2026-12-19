"""Coding memory 的来源与检索数据模型."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast

if TYPE_CHECKING:
    from dmsa.memory.adapters.media import ImagePart

from dmsa.errors import MemoryLayerError


class CodingMemoryError(MemoryLayerError):
    """Coding memory 基础异常."""


class CodingMemoryValidationError(CodingMemoryError):
    """请求或嵌入数据不符合接口约束."""


class CodingMemoryConflictError(CodingMemoryError):
    """幂等键已被不同来源内容占用."""


class DenseScopeTooLargeError(CodingMemoryError):
    """Dense reference scan 超出显式范围上限."""


def require_text(value: object, field: str) -> None:
    """校验必填纯文本字段并保证可存入 UTF-8 数据库."""
    if not isinstance(value, str) or not value.strip():
        raise CodingMemoryValidationError(f"{field} must be nonempty text")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise CodingMemoryValidationError(f"{field} must be valid Unicode") from exc


def require_identifier(value: object, field: str) -> None:
    """校验参与稳定标识或 scope 的文本字段。."""
    require_text(value, field)
    if "\0" in cast(str, value):
        raise CodingMemoryValidationError(f"{field} must not contain NUL")


# 时间戳统一口径: 写入/检索链路的时间戳一律是 Unix 秒. 毫秒量级(~1e12)的误传
# 若被当成秒, 会写成公元 5 万年的 created_at 并让 as-of 过滤失效, 因此在边界直接拒绝.
MAX_UNIX_SECONDS = 32_503_680_000  # 公元 3000-01-01


def require_unix_seconds(value: object, field: str) -> None:
    """校验时间戳字段是 Unix 秒而不是毫秒."""
    if type(value) is not int or not 0 <= value < MAX_UNIX_SECONDS:
        raise CodingMemoryValidationError(
            f"{field} must be Unix seconds in [0, {MAX_UNIX_SECONDS}); "
            "pass seconds, not milliseconds"
        )


@dataclass(frozen=True)
class SourceMessage:
    """一条有序、已规范化的纯文本来源消息."""

    role: str
    content: str
    timestamp: int | None = None
    parts: tuple[str | ImagePart, ...] = ()

    def __post_init__(self) -> None:
        """拒绝内容部件及非法原始字段."""
        require_text(self.role, "role")
        require_text(self.content, "content")
        if self.timestamp is not None:
            require_unix_seconds(self.timestamp, "timestamp")


def require_optional_identifier(value: object, field: str) -> None:
    """校验可缺省的标识字段: 空字符串表示不启用该维度."""
    if not isinstance(value, str):
        raise CodingMemoryValidationError(f"{field} must be text")
    if value:
        require_identifier(value, field)


def normalize_messages(messages: Iterable[SourceMessage]) -> tuple[SourceMessage, ...]:
    """校验并冻结一组有序的纯文本来源消息."""
    try:
        result = tuple(messages)
    except TypeError as exc:
        raise CodingMemoryValidationError("messages must be iterable") from exc
    if not result:
        raise CodingMemoryValidationError("messages must not be empty")
    for message in result:
        if not isinstance(message, SourceMessage):
            raise CodingMemoryValidationError("messages must contain SourceMessage objects")
        require_text(message.role, "role")
        require_text(message.content, "content")
        if message.timestamp is not None and (
            type(message.timestamp) is not int or message.timestamp < 0
        ):
            raise CodingMemoryValidationError("timestamp must be a nonnegative integer")
    return result


@dataclass(frozen=True)
class SearchPolicy:
    """有界检索通道、扩展和证据预算设置."""

    exact_weight: float = 1.0
    sparse_weight: float = 1.0
    dense_weight: float = 1.0
    experience_weight: float = 1.0
    anchor_weight: float = 0.6
    chunk_size: int = 1800
    chunk_overlap: int = 160
    stale_penalty: float = 0.01
    skeleton_depth: int = 6
    relation_window: int = 0
    candidate_limit: int = 240
    neighbor_window: int = 1
    max_chars: int = 120000
    per_session_limit: int = 40
    redundancy_threshold: float = 0.93
    dense_scan_limit: int = 10000
    max_tokens: int = 32000
    # 证据条数上限: 平台固定 top_k=100, 这里给足额度, 实际条数由 top_k、
    # 字符预算与 token 预算共同收敛, 不再用一个远小于 top_k 的默认值截断。
    evidence_limit: int = 200
    score_floor_ratio: float = 0.45
    per_path_limit: int = 12
    min_evidence: int = 4
    trust_weight: float = 0.02
    admission_similarity: float = 0.95
    # 证据质量调分相对通道 RRF 分数的比例: 调分项量级比通道排名差大一个数量级,
    # 不加限制时会整体压过通道排名, 使不同查询排出几乎相同的结果。
    adjustment_weight: float = 0.25
    # lineage 通道默认关闭: 开启后 superseded 卡仍可被召回但会被降权并带标记。
    lineage_window: int = 0
    # 锚点作用域的验证强度先验默认关闭; 只调分, 不创建新候选。
    verification_weight: float = 0.0
    diagnostic_weight: float = 1.0
    observation_weight: float = 0.0
    slot_packing: int = 0
    history_chain: int = 0
    applicability: int = 0
    # 1214 五个方向的分项开关, 全部默认关闭 (0 = 沿用原路径):
    # scope_revision 条件化局部更新 (01) / support_state 失效传播与历史一致性 (05) /
    # recheck 库内证据复查 (02) / evidence_sets 完整证据组合 (03) / source_span 原始
    # 证据定位 (04)。取值含义见 docs/algorithms/1214-*.md, 由
    # dmsa.memory.kernel.features 的共享加载工厂从 DMSA_FEATURE_* 读入。
    scope_revision: int = 0
    support_state: int = 0
    recheck: int = 0
    evidence_sets: int = 0
    source_span: int = 0
    cjk_bigrams: bool = False
    dense_only: bool = False

    def __post_init__(self) -> None:
        """拒绝非有限权重、布尔整数和无界策略值."""
        if type(self.cjk_bigrams) is not bool or type(self.dense_only) is not bool:
            raise CodingMemoryValidationError("expected boolean retrieval switches")
        weights = (self.exact_weight, self.sparse_weight, self.dense_weight, self.experience_weight)
        for value in (
            *weights,
            self.redundancy_threshold,
            self.score_floor_ratio,
            self.trust_weight,
            self.admission_similarity,
            self.adjustment_weight,
            self.verification_weight,
            self.diagnostic_weight,
            self.observation_weight,
        ):
            if isinstance(value, bool) or not isinstance(value, (float, int)):
                raise CodingMemoryValidationError("policy weights must be finite numbers")
            if not math.isfinite(value):
                raise CodingMemoryValidationError("policy weights must be finite numbers")
        if any(not 0 <= value <= 10 for value in weights[:3]) or sum(weights[:3]) == 0:
            raise CodingMemoryValidationError("channel weights must be in [0, 10] and not all zero")
        if not 0 <= self.experience_weight <= 10:
            raise CodingMemoryValidationError("experience_weight must be in [0, 10]")
        if not 0 <= self.anchor_weight <= 10:
            raise CodingMemoryValidationError("anchor_weight must be in [0, 10]")
        if not 0 <= self.trust_weight <= 1:
            raise CodingMemoryValidationError("trust_weight must be in [0, 1]")
        if not 0 <= self.admission_similarity <= 1:
            raise CodingMemoryValidationError("admission_similarity must be in [0, 1]")
        if not 0 <= self.stale_penalty <= 1:
            raise CodingMemoryValidationError("stale_penalty must be in [0, 1]")
        if not 0 <= self.adjustment_weight <= 10:
            raise CodingMemoryValidationError("adjustment_weight must be in [0, 10]")
        if not 0 <= self.observation_weight <= 1:
            raise CodingMemoryValidationError("observation_weight must be in [0, 1]")
        if not 0 <= self.diagnostic_weight <= 1:
            raise CodingMemoryValidationError("diagnostic_weight must be in [0, 1]")
        if not 0 <= self.verification_weight <= 1:
            raise CodingMemoryValidationError("verification_weight must be in [0, 1]")
        if any(
            type(value) is not int or not lower <= value <= upper
            for value, lower, upper in (
                (self.slot_packing, 0, 1),
                (self.history_chain, 0, 2),
                (self.applicability, 0, 1),
                (self.chunk_size, 200, 8000),
                (self.chunk_overlap, 0, 2000),
                (self.skeleton_depth, 0, 40),
                (self.relation_window, 0, 20),
                (self.lineage_window, 0, 3),
                (self.scope_revision, 0, 2),
                (self.support_state, 0, 2),
                (self.recheck, 0, 2),
                (self.evidence_sets, 0, 2),
                (self.source_span, 0, 2),
            )
        ):
            raise CodingMemoryValidationError("policy integer outside allowed bounds")
        if self.chunk_overlap >= self.chunk_size:
            raise CodingMemoryValidationError("chunk_overlap must be smaller than chunk_size")
        if not 0 <= self.score_floor_ratio <= 1:
            raise CodingMemoryValidationError("score_floor_ratio must be in [0, 1]")
        bounds = (
            (self.candidate_limit, 1, 1000),
            (self.neighbor_window, 0, 10),
            (self.max_chars, 1, 1000000),
            (self.per_session_limit, 1, 1000),
            (self.dense_scan_limit, 1, 100000),
            (self.max_tokens, 1, 1000000),
            (self.evidence_limit, 1, 1000),
            (self.per_path_limit, 1, 1000),
            (self.min_evidence, 0, 1000),
        )
        for value, lower, upper in bounds:
            if type(value) is not int or not lower <= value <= upper:
                raise CodingMemoryValidationError("policy integer outside allowed bounds")
        if not 0 <= self.redundancy_threshold <= 1:
            raise CodingMemoryValidationError("redundancy_threshold must be in [0, 1]")


@dataclass(frozen=True)
class SearchHit:
    """稳定来源 ID、带 provenance 的证据文本及排序分数."""

    id: str
    content: str
    score: float


@dataclass(frozen=True)
class CorpusState:
    """在单一 SQLite 快照中读取的 scope revision 与来源指纹."""

    revision: int
    fingerprint: str


class Embedder(Protocol):
    """批量嵌入器接口, 实例还须提供 fingerprint 或 name 字符串."""

    dimension: int

    def embed_batch(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """返回与输入一一对应的向量."""
