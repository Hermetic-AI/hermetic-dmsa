"""策略沙箱：只做配对回放与门禁裁决，绝不激活任何策略。

沙箱与 :meth:`dmsa.gradient.integrated.IntegratedRSI.evolve` 共用同一套回放
与门禁实现，但不写 ``rsi_active``、不注册候选、不调用模型，因此可以在只读
能力下安全地回答「这个策略改动在现有标注样本上会不会被门禁接受」。
``scope`` 允许是 ``/api/facets`` 给出的 ``user#repo`` 分区键：``rsi_*`` 表按
记忆层 ``user_id`` 存放，因此先拆键再查活动策略与标注样本，响应回显调用方原值。
"""

from __future__ import annotations

import json
from dataclasses import asdict, fields
from typing import Any

from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.policy import OfflineRSIError, RetrievalPolicy
from dmsa.gradient.replay import gate, run_replay
from dmsa.gradient.replay_models import digest
from dmsa.memory import CodingMemory, SearchPolicy

# 回放预算由基线策略固定：改动这两个字段会让配对比较失去可比性。
BUDGET_FIELDS = ("max_chars", "max_tokens")
DEFAULT_TOP_K = 100
MAX_TOP_K = 200
_POLICY_FIELDS = frozenset(item.name for item in fields(SearchPolicy))


def active_policy(
    memory: CodingMemory, store: RetrievalFeedbackStore, scope: str
) -> RetrievalPolicy:
    """读取 scope 的活动策略；从未激活过时回退到记忆库默认策略。"""
    row = store.db.execute(
        "SELECT v.policy FROM rsi_active a JOIN rsi_versions v "
        "ON a.scope=v.scope AND a.version=v.version WHERE a.scope=?",
        (scope,),
    ).fetchone()
    if row is None:
        return RetrievalPolicy(memory.policy)
    try:
        body = json.loads(str(row[0]))
    except (TypeError, ValueError) as exc:
        raise ConsoleError("stored active policy is malformed") from exc
    if not isinstance(body, dict):
        raise ConsoleError("stored active policy is malformed")
    try:
        return RetrievalPolicy.from_dict(body)
    except OfflineRSIError as exc:
        raise ConsoleError(exc.message) from exc


def validate_overrides(overrides: Any) -> dict[str, int | float]:
    """校验策略改动：字段必须存在、数值必须有限、预算字段不允许改动。"""
    if not isinstance(overrides, dict) or not overrides:
        raise ConsoleError("policy_overrides must be a nonempty object")
    unknown = sorted(set(overrides) - _POLICY_FIELDS)
    if unknown:
        raise ConsoleError(f"unknown policy fields: {unknown}")
    budget = sorted(set(overrides) & set(BUDGET_FIELDS))
    if budget:
        raise ConsoleError(f"{budget} are fixed by the baseline replay budget")
    cleaned: dict[str, int | float] = {}
    for key, value in overrides.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConsoleError(f"policy field {key} must be a number")
        cleaned[str(key)] = value
    return cleaned


def run_sandbox(
    memory: CodingMemory,
    store: RetrievalFeedbackStore,
    policy_overrides: Any,
    *,
    scope: str,
    top_k: int = DEFAULT_TOP_K,
) -> dict[str, Any]:
    """在现有标注样本上回放候选策略并返回门禁结论；不激活、不注册、不写库。"""
    if not isinstance(scope, str) or not scope.strip():
        raise ConsoleError("scope must be nonempty text")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= MAX_TOP_K:
        raise ConsoleError(f"top_k must be an integer between 1 and {MAX_TOP_K}")
    overrides = validate_overrides(policy_overrides)
    user_id, _repo = split_scope_key(scope)
    baseline = active_policy(memory, store, user_id)
    try:
        candidate = baseline.changed(**overrides)
    except OfflineRSIError as exc:
        raise ConsoleError(exc.message) from exc
    cases = store.cases(user_id)
    if not cases:
        raise ConsoleError("no labeled replay cases for this scope")
    try:
        report = run_replay(
            memory,
            baseline,
            candidate,
            cases,
            top_k=top_k,
            max_chars=baseline.search.max_chars,
            max_tokens=baseline.search.max_tokens,
            development_only=True,
        )
    except OfflineRSIError as exc:
        raise ConsoleError(exc.message) from exc
    return {
        "scope": scope,
        "activated": False,
        "accepted": gate(report),
        "top_k": top_k,
        "cases": len(cases),
        "overrides": overrides,
        "baseline_version": digest(asdict(baseline.search)),
        "candidate_version": digest(asdict(candidate.search)),
        "policy": asdict(candidate.search),
        "metrics": {
            "mean_recall_before": report.mean_recall_before,
            "mean_recall_after": report.mean_recall_after,
            "mean_ndcg_before": report.mean_ndcg_before,
            "mean_ndcg_after": report.mean_ndcg_after,
            "tokens_before": report.tokens_before,
            "tokens_after": report.tokens_after,
        },
        "report": report.to_dict(),
        "report_hash": report.report_hash,
    }
