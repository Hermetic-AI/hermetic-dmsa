"""外部记忆后端臂的执行：写入 → 检索 → 同一个 reader → 同一套判分。

与 DMSA 自研臂唯一的差别是"证据从哪来"：reader、提示格式、判分函数与差旅槽位
指标完全复用，因此同一张报告里的数字可以横比。

口径约定：
- 写入按 scope 去重：同一条旅程（``travel.arc_id``）的多个探针共享同一份记忆，
  只写一次，避免把同一段历史重复喂给后端；
- 后端不可用时该臂记 ``skipped`` 并写明原因，**不写 0**；
- ``evidence_recall`` 恒为 ``None``：外部后端不返回会话级映射。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from benchmarks.vertical import cjk
from benchmarks.vertical.external_backends import (
    DEFAULT_TIMEOUT,
    DEFAULT_URLS,
    EXTERNAL_ARMS,
    ExternalBackend,
    ExternalBackendError,
    build_backend,
)
from benchmarks.vertical.qa import ask_ollama, extract_answer, hits_evidence, score_answer
from benchmarks.vertical.travel_metrics import compute_travel_metrics
from dmsa.observability import get_logger

_logger = get_logger("benchmarks.vertical.external_run")

AskCall = Callable[..., dict[str, Any]]


@dataclass
class ExternalRunner:
    """一次评测里的外部后端集合：可用性、已写入的 scope 与耗时。"""

    backends: dict[str, ExternalBackend] = field(default_factory=dict)
    unavailable: dict[str, str] = field(default_factory=dict)
    _ingested: set[tuple[str, str]] = field(default_factory=set)
    _ingest_seconds: dict[tuple[str, str], float] = field(default_factory=dict)
    _ingest_sessions: dict[tuple[str, str], int] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        arms: tuple[str, ...],
        *,
        urls: dict[str, str] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> ExternalRunner:
        """按臂构造后端并探活；不可用的后端只记录原因，不中断整轮。"""
        runner = cls()
        for name in dict.fromkeys(arm for arm in arms if arm in EXTERNAL_ARMS):
            url = (urls or {}).get(name) or DEFAULT_URLS[name]
            try:
                backend = build_backend(name, base_url=url, timeout=timeout)
                backend.health()
            except ExternalBackendError as exc:
                runner.unavailable[name] = str(exc)
                _logger.warning("external backend unavailable", backend=name, reason=str(exc)[:160])
                continue
            runner.backends[name] = backend
        return runner

    def describe(self) -> dict[str, Any]:
        """返回写进 ``run_metadata`` 的后端可用性快照。"""
        return {
            "available": sorted(self.backends),
            "unavailable": dict(self.unavailable),
        }

    def close(self) -> None:
        """关闭全部后端连接。"""
        for backend in self.backends.values():
            backend.close()

    def skipped(self, arm: str) -> dict[str, Any]:
        """返回该臂的 ``skipped`` 结果。"""
        return {
            "skipped": True,
            "reason": self.unavailable.get(arm, "external backend not configured"),
            "external_backend": arm,
        }

    def prepare(self, arm: str, record: dict[str, Any]) -> tuple[float, int]:
        """确保该 scope 已写入；返回 (写入秒数, 写入会话数)。"""
        backend = self.backends[arm]
        scope = scope_for(record)
        key = (arm, scope)
        if key in self._ingested:
            return self._ingest_seconds[key], self._ingest_sessions[key]
        backend.reset(scope)
        started = time.perf_counter()
        sessions = 0
        ids = [str(item) for item in record.get("haystack_session_ids") or []]
        dates = [str(item) for item in record.get("haystack_dates") or []]
        haystack = record.get("haystack_sessions") or []
        for index, messages in enumerate(haystack):
            if not isinstance(messages, list) or not messages:
                continue
            backend.add_session(
                scope,
                messages,
                session_id=ids[index] if index < len(ids) else "",
                date=dates[index] if index < len(dates) else "",
            )
            sessions += 1
        elapsed = round(time.perf_counter() - started, 3)
        self._ingested.add(key)
        self._ingest_seconds[key] = elapsed
        self._ingest_sessions[key] = sessions
        _logger.info(
            "external ingest done", backend=arm, scope=scope, sessions=sessions, seconds=elapsed
        )
        return elapsed, sessions


def scope_for(record: dict[str, Any]) -> str:
    """决定写入 scope：差旅按旅程共享，其它数据集按题目隔离。"""
    travel = record.get("travel")
    if isinstance(travel, dict) and travel.get("arc_id"):
        return f"arc-{travel['arc_id']}"
    return f"q-{record.get('question_id')}"


def build_external_prompt(question: str, evidence: str) -> str:
    """与 DMSA 臂一致的提示格式（无选项）。"""
    head = f"Excerpts:\n{evidence}\n\n" if evidence else ""
    return f"{head}Question: {question}\nAnswer:"


def run_external_arm(
    runner: ExternalRunner,
    arm: str,
    record: dict[str, Any],
    *,
    top_k: int,
    max_chars: int,
    ollama_url: str,
    model: str,
    use_cjk: bool = False,
    keep_evidence: bool = False,
    ask: AskCall = ask_ollama,
) -> dict[str, Any]:
    """执行一个外部后端臂，返回与 DMSA 臂同形状的结果。"""
    if arm not in runner.backends:
        return runner.skipped(arm)
    backend = runner.backends[arm]
    ingest_seconds, ingest_sessions = runner.prepare(arm, record)
    scope = scope_for(record)
    started = time.perf_counter()
    hits = backend.search(scope, str(record.get("question", "")), top_k)
    search_seconds = round(time.perf_counter() - started, 3)
    evidence = hits_evidence(hits, max_chars)
    call = ask(ollama_url, model, build_external_prompt(str(record.get("question", "")), evidence))
    answer = extract_answer(str(call["answer"]))
    raw_gold = record.get("answer")
    golds = [str(item) for item in (raw_gold if isinstance(raw_gold, list) else [raw_gold])]
    scoring = cjk.score_answer if use_cjk else score_answer
    result: dict[str, Any] = {
        "answer": answer,
        "answer_raw": str(call["answer"]),
        "abstained": False,
        "coverage": None,
        "seconds": float(call["seconds"]),
        "prompt_tokens": call["prompt_tokens"],
        "eval_tokens": call["eval_tokens"],
        "evidence_chars": len(evidence),
        "evidence_recall": None,
        "external_backend": arm,
        "external_ingest_seconds": ingest_seconds,
        "external_ingest_sessions": ingest_sessions,
        "external_search_seconds": search_seconds,
        "external_hit_count": len(hits),
        **scoring(answer, golds),
    }
    if keep_evidence:
        result["evidence_text"] = evidence
    travel = record.get("travel")
    if isinstance(travel, dict):
        result.update(compute_travel_metrics(travel, list(hits), answer))
    return result
