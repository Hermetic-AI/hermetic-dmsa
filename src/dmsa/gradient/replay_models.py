"""离线检索回放证据数据模型."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

from dmsa.gradient.policy import OfflineRSIError

GATE_VERSION = "offline-rsi-gate-v3"
TRANSPARENCY_FIELDS = ("supersession_delivery", "provenance_accuracy")

# 排序指标的口径版本（方案 §2.6: 排序分母需要补测）.
# ``ndcg``: 旧口径, 理想排序按全部相关条数计算 —— 实验只取前 K 条时,
#   相关条数多于 K 的样本即使前 K 全对也拿不到满分, 数值系统性偏低;
# ``ndcg_truncated``: 标准截断口径, 理想排序同样截到 min(K, 相关条数)
#   （对照 scikit-learn ndcg_score 定义）。旧字段保留, 两者并存并在报告里
#   标注版本, 历史分数可按口径追溯。
METRIC_VERSIONS = {
    "ndcg": "untruncated-ideal-v1 (legacy, denominators over all relevant items)",
    "ndcg_truncated": "ideal-cut-at-k-v1 (ideal DCG truncated to min(K, |relevant|))",
    "recall": "full-denominator-v1 (recall@K divided by all relevant items)",
}


def _log2(value: int) -> float:
    """返回以 2 为底的对数, 供 NDCG 折损计算使用."""
    return math.log2(value)


def digest(value: object) -> str:
    """返回规范 JSON SHA-256 摘要."""
    try:
        payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    except (TypeError, ValueError) as exc:
        raise OfflineRSIError("value is not canonically serializable") from exc
    return hashlib.sha256(payload.encode()).hexdigest()


def search_coordinates(repo: str, valid_at: str | None) -> dict[str, str]:
    """只转交实际指定的日期，兼容原有的无日期检索适配器。"""
    return {"repo": repo} if valid_at is None else {"repo": repo, "valid_at": valid_at}


@dataclass(frozen=True)
class ReplayCase:
    """带分层标签的开发集样本."""

    case_id: str
    user_id: str
    query: str
    relevant_ids: tuple[str, ...]
    slice: str
    noise_group: str = "default"
    top_k: int | None = None
    valid_at: str | None = None

    def __post_init__(self) -> None:
        """拒绝缺失标签、可变相关 ID 和非文本字段."""
        if self.top_k is not None and (type(self.top_k) is not int or self.top_k < 1):
            raise OfflineRSIError("invalid trace top_k")
        if any(
            not isinstance(x, str) or not x.strip()
            for x in (self.case_id, self.user_id, self.query, self.slice, self.noise_group)
        ):
            raise OfflineRSIError("replay case requires nonempty text fields")
        if (
            not isinstance(self.relevant_ids, tuple)
            or not self.relevant_ids
            or any(not isinstance(x, str) or not x for x in self.relevant_ids)
            or len(set(self.relevant_ids)) != len(self.relevant_ids)
        ):
            raise OfflineRSIError("replay case requires unique relevant IDs")


@dataclass(frozen=True)
class CaseResult:
    """一个样本实际召回的稳定 ID 及预算用量, 可附带透明度维度测量."""

    case_id: str
    retrieved_ids: tuple[str, ...]
    relevant_ids: tuple[str, ...]
    slice: str
    used_chars: int = 0
    used_tokens: int = 0
    supersession_delivery: float | None = None
    provenance_accuracy: float | None = None

    @property
    def recall(self) -> float:
        """返回样本的相关证据召回率."""
        overlap = len(set(self.retrieved_ids) & set(self.relevant_ids))
        return overlap / max(1, len(self.relevant_ids))

    @property
    def ndcg(self) -> float:
        """返回旧口径 NDCG: 理想排序按全部相关条数计算, 不随返回长度截断.

        实验只取前 K 条时, 相关条数多于 K 的样本即使前 K 全对也低于 1;
        保留此口径以追溯历史分数, 标准截断口径见 :meth:`ndcg_truncated`.
        """
        relevant = set(self.relevant_ids)
        if not relevant:
            return 0.0
        dcg = sum(
            1.0 / _log2(rank + 1)
            for rank, item in enumerate(self.retrieved_ids, 1)
            if item in relevant
        )
        ideal = sum(1.0 / _log2(rank + 1) for rank in range(1, len(relevant) + 1))
        return dcg / ideal if ideal else 0.0

    @property
    def ndcg_truncated(self) -> float:
        """返回标准截断口径 NDCG: 理想 DCG 同样截到 min(K, 相关条数).

        K 是实际返回长度（实验协议已按 top_k 截断）, 分母不再被「相关条数
        多于 K」压低; 口径版本见 :data:`METRIC_VERSIONS`.
        """
        relevant = set(self.relevant_ids)
        k = len(self.retrieved_ids)
        if not relevant or k == 0:
            return 0.0
        dcg = sum(
            1.0 / _log2(rank + 1)
            for rank, item in enumerate(self.retrieved_ids, 1)
            if item in relevant
        )
        ideal = sum(1.0 / _log2(rank + 1) for rank in range(1, min(k, len(relevant)) + 1))
        return dcg / ideal if ideal else 0.0


def result_dict(value: CaseResult) -> dict[str, Any]:
    """将结果转为规范 JSON 字段, 未测量的透明度维度不落键以保持历史摘要稳定."""
    payload: dict[str, Any] = {
        "case_id": value.case_id,
        "retrieved_ids": value.retrieved_ids,
        "relevant_ids": value.relevant_ids,
        "slice": value.slice,
        "used_chars": value.used_chars,
        "used_tokens": value.used_tokens,
    }
    for field in TRANSPARENCY_FIELDS:
        measured = getattr(value, field)
        if measured is not None:
            payload[field] = measured
    return payload


@dataclass(frozen=True)
class ReplayReport:
    """绑定策略、语料、样本及预算的不可变配对结果."""

    baseline_hash: str
    candidate_hash: str
    corpus_hash: str
    cases_hash: str
    top_k: int
    max_chars: int
    max_tokens: int
    before: tuple[CaseResult, ...]
    after: tuple[CaseResult, ...]
    gate_version: str = GATE_VERSION

    @property
    def report_hash(self) -> str:
        """返回完整证据报告摘要."""
        return digest(self.to_dict())

    @staticmethod
    def _mean(values: tuple[float, ...]) -> float:
        """返回样本均值, 空集合按零处理."""
        return sum(values) / len(values) if values else 0.0

    @staticmethod
    def _mean_optional(values: tuple[float | None, ...]) -> float | None:
        """返回样本均值; 任一样本未测量时整个维度视为未测量."""
        present = tuple(item for item in values if item is not None)
        if len(present) != len(values):
            return None
        return ReplayReport._mean(present)

    @property
    def mean_recall_before(self) -> float:
        """返回基线平均召回率."""
        return self._mean(tuple(item.recall for item in self.before))

    @property
    def mean_recall_after(self) -> float:
        """返回候选平均召回率."""
        return self._mean(tuple(item.recall for item in self.after))

    @property
    def mean_ndcg_before(self) -> float:
        """返回基线平均排序质量."""
        return self._mean(tuple(item.ndcg for item in self.before))

    @property
    def mean_ndcg_after(self) -> float:
        """返回候选平均排序质量."""
        return self._mean(tuple(item.ndcg for item in self.after))

    @property
    def mean_ndcg_truncated_before(self) -> float:
        """返回基线平均标准截断 NDCG."""
        return self._mean(tuple(item.ndcg_truncated for item in self.before))

    @property
    def mean_ndcg_truncated_after(self) -> float:
        """返回候选平均标准截断 NDCG."""
        return self._mean(tuple(item.ndcg_truncated for item in self.after))

    @property
    def mean_supersession_before(self) -> float | None:
        """返回基线取代信息送达率, 未测量返回 None."""
        return self._mean_optional(tuple(item.supersession_delivery for item in self.before))

    @property
    def mean_supersession_after(self) -> float | None:
        """返回候选取代信息送达率, 未测量返回 None."""
        return self._mean_optional(tuple(item.supersession_delivery for item in self.after))

    @property
    def mean_provenance_before(self) -> float | None:
        """返回基线 provenance 正确性, 未测量返回 None."""
        return self._mean_optional(tuple(item.provenance_accuracy for item in self.before))

    @property
    def mean_provenance_after(self) -> float | None:
        """返回候选 provenance 正确性, 未测量返回 None."""
        return self._mean_optional(tuple(item.provenance_accuracy for item in self.after))

    @property
    def tokens_before(self) -> int:
        """返回基线证据 token 总量."""
        return sum(item.used_tokens for item in self.before)

    @property
    def tokens_after(self) -> int:
        """返回候选证据 token 总量."""
        return sum(item.used_tokens for item in self.after)

    def to_dict(self) -> dict[str, Any]:
        """返回可持久化的规范字段, 含排序指标口径版本."""
        return {
            "baseline_hash": self.baseline_hash,
            "candidate_hash": self.candidate_hash,
            "corpus_hash": self.corpus_hash,
            "cases_hash": self.cases_hash,
            "top_k": self.top_k,
            "max_chars": self.max_chars,
            "max_tokens": self.max_tokens,
            "before": [result_dict(x) for x in self.before],
            "after": [result_dict(x) for x in self.after],
            "gate_version": self.gate_version,
            "metric_versions": dict(METRIC_VERSIONS),
        }
