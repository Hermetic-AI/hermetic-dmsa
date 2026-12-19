"""外部记忆后端臂：协议适配、可用性降级与同形状结果。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from benchmarks.vertical.backend_mem0 import Mem0Backend
from benchmarks.vertical.backend_memobase import MemobaseBackend
from benchmarks.vertical.external_backends import (
    EXTERNAL_ARMS,
    ExternalBackendError,
    ExternalHit,
    build_backend,
)
from benchmarks.vertical.external_run import ExternalRunner, run_external_arm, scope_for
from benchmarks.vertical.multi_report import summarize

MEM0_URL = "http://127.0.0.1:18888"
MEMOBASE_URL = "http://127.0.0.1:8019"


class _Response:
    """假 HTTP 响应。"""

    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.content = b"{}" if payload is None else json.dumps(payload).encode("utf-8")

    def json(self) -> Any:
        return self._payload


class _Session:
    """按 URL 与方法路由的假会话；记录每次调用。"""

    def __init__(self, overrides: dict[str, _Response] | None = None) -> None:
        self.overrides = overrides or {}
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> _Response:
        """按路由规则返回响应。"""
        self.calls.append({"method": method, "url": url, **kwargs})
        for fragment, response in self.overrides.items():
            if fragment in url:
                return response
        return _Response(_default_payload(method, url))

    def close(self) -> None:
        """兼容 requests.Session 接口。"""


def _default_payload(method: str, url: str) -> Any:
    """给出后端在正常路径上的默认响应。"""
    if method == "DELETE":
        return {"errno": 0, "data": None}
    if "/search" in url:
        return {"results": [{"id": "m1", "memory": "住靠窗"}]}
    if "/memories" in url:
        if method == "GET":
            return {"results": [{"id": "m1", "memory": "住靠窗"}]}
        return {"results": []}
    if "blobs/insert" in url:
        return {"errno": 0, "data": {"id": "blob1"}}
    if "buffer" in url:
        return {"errno": 0, "data": {"results": []}}
    if "users/profile" in url:
        return {"errno": 0, "data": {"profiles": [{"id": "p1", "content": "靠窗"}]}}
    if "event/search" in url:
        return {"errno": 0, "data": {"events": []}}
    if "event" in url:
        return {"errno": 0, "data": {"events": []}}
    if "/users" in url:
        return {"errno": 0, "data": {"id": "u1"}}
    return {"errno": 0, "data": {}}


def _mem0_session() -> _Session:
    return _Session()


def test_mem0_backend_writes_and_searches() -> None:
    """写入走 /memories，检索走 /search，命中取回记忆正文。"""
    session = _mem0_session()
    backend = Mem0Backend(MEM0_URL, session=session)

    backend.add_session("scope-1", [{"role": "user", "content": "我住靠窗"}], session_id="s1")
    hits = backend.search("scope-1", "我住哪", 3)

    assert session.calls[0]["method"] == "POST"
    assert session.calls[0]["url"].endswith("/memories")
    assert session.calls[1]["method"] == "POST"
    assert session.calls[1]["url"].endswith("/search")
    assert hits == [ExternalHit(id="m1", content="住靠窗", score=None)]


def test_mem0_backend_uses_list_api_for_empty_query() -> None:
    """空查询改走列表接口：/search 拒绝空 query。"""
    session = _Session()
    backend = Mem0Backend(MEM0_URL, session=session)

    hits = backend.search("scope-1", "  ", 2)

    assert session.calls[0]["method"] == "GET"
    assert session.calls[0]["url"].endswith("/memories")
    assert hits[0].content == "住靠窗"


def test_mem0_backend_reset_ignores_missing_user() -> None:
    """删除不存在的用户视为成功，不中断评测。"""
    session = _Session({"/memories": _Response({}, status_code=404)})
    backend = Mem0Backend(MEM0_URL, session=session)

    backend.reset("scope-1")

    assert session.calls[0]["method"] == "DELETE"


def test_mem0_backend_reports_http_failure() -> None:
    """后端返回 5xx 时抛后端错误，不静默当成空结果。"""
    session = _Session({"/memories": _Response({"detail": "boom"}, status_code=500)})
    backend = Mem0Backend(MEM0_URL, session=session)

    with pytest.raises(ExternalBackendError, match="500"):
        backend.health()


def test_memobase_backend_requires_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """缺少令牌时直接判定不可用，由上层记 skipped。"""
    monkeypatch.delenv("MEMOBASE_API_KEY", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    with pytest.raises(ExternalBackendError, match="MEMOBASE_API_KEY"):
        MemobaseBackend(MEMOBASE_URL)


def test_local_memobase_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """仅回环默认服务使用配置文件，进程令牌优先且不污染环境。"""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("MEMOBASE_API_KEY", raising=False)
    folder = tmp_path / ".dmsa"
    folder.mkdir()
    source = tmp_path / ".env"
    (folder / "memobase-env-path").write_text(str(source), encoding="utf8")
    with pytest.raises(ExternalBackendError, match="不可读"):
        MemobaseBackend(MEMOBASE_URL)
    source.write_text("MEMOBASE_ACCESS_TOKEN='fixture'\n", encoding="utf-8-sig")
    with pytest.raises(ExternalBackendError, match="MEMOBASE_API_KEY"):
        MemobaseBackend("https://example.org")
    session = _Session()
    MemobaseBackend(MEMOBASE_URL, session=session).health()
    assert session.calls[-1]["headers"]["Authorization"] == "Bearer fixture"
    assert "MEMOBASE_API_KEY" not in os.environ
    monkeypatch.setenv("MEMOBASE_API_KEY", "explicit")
    MemobaseBackend(MEMOBASE_URL, session=session).health()
    assert session.calls[-1]["headers"]["Authorization"] == "Bearer explicit"


def test_memobase_backend_writes_flushes_and_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """写入顺序是 insert → flush，检索返回 profile 正文。"""
    monkeypatch.setenv("MEMOBASE_API_KEY", "token")
    session = _Session()
    backend = MemobaseBackend(MEMOBASE_URL, session=session)

    backend.add_session("scope-1", [{"role": "user", "content": "我住靠窗"}], session_id="s1")
    hits = backend.search("scope-1", "我住哪", 3)

    methods = [call["method"] for call in session.calls]
    assert "POST" in methods
    assert any("blobs/insert" in call["url"] for call in session.calls)
    assert any("buffer" in call["url"] for call in session.calls)
    assert hits[0].content == "靠窗"


def test_build_backend_rejects_unknown_name() -> None:
    """未知后端名直接报错，避免静默跳过对照臂。"""
    with pytest.raises(ExternalBackendError, match="外部记忆后端"):
        build_backend("unknown-backend")


def test_external_runner_marks_unavailable_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """后端不可用时记录原因，该臂在报告里是 skipped 而不是 0。"""
    monkeypatch.setattr(
        "benchmarks.vertical.external_run.build_backend",
        lambda *args, **kwargs: (_ for _ in ()).throw(ExternalBackendError("连不上")),
    )
    runner = ExternalRunner.create(("mem0",))

    assert runner.unavailable["mem0"] == "连不上"
    assert runner.skipped("mem0")["skipped"] is True
    assert runner.describe()["available"] == []


def test_scope_is_shared_per_travel_arc() -> None:
    """同一旅程的多个探针共享一个 scope，避免重复写入。"""
    record = {"question_id": "arc-1/p1", "travel": {"arc_id": "arc-1"}}
    other = {"question_id": "arc-1/p2", "travel": {"arc_id": "arc-1"}}
    plain = {"question_id": "q-1"}

    assert scope_for(record) == scope_for(other) == "arc-arc-1"
    assert scope_for(plain) == "q-q-1"


def _travel_record() -> dict[str, Any]:
    return {
        "question_id": "arc-1/p1",
        "question": "我住哪种房间？",
        "question_type": "travel",
        "answer": None,
        "haystack_session_ids": ["s1"],
        "haystack_dates": ["2026/03/01"],
        "haystack_sessions": [[{"role": "user", "content": "我住靠窗"}]],
        "travel": {
            "arc_id": "arc-1",
            "slots": {
                "room": {"current": "靠窗", "superseded": [], "expired": [], "deleted_values": []}
            },
            "expected_adopted_slots": ["room"],
            "expected_ignored_slots": [],
            "relevant_slots": ["room"],
            "forbidden_values": [],
        },
    }


def test_run_external_arm_returns_same_shape() -> None:
    """外部臂的结果字段与 DMSA 臂一致，evidence_recall 恒为 None。"""
    session = _Session()
    backend = Mem0Backend(MEM0_URL, session=session)
    runner = ExternalRunner(backends={"mem0": backend})

    def _ask(url: str, model: str, prompt: str, **kwargs: Any) -> dict[str, Any]:
        return {"answer": "靠窗", "seconds": 0.1, "prompt_tokens": 10, "eval_tokens": 2}

    result = run_external_arm(
        runner,
        "mem0",
        _travel_record(),
        top_k=3,
        max_chars=400,
        ollama_url="http://127.0.0.1:11434",
        model="m",
        ask=_ask,
    )

    assert result["evidence_recall"] is None
    assert result["external_backend"] == "mem0"
    assert result["external_ingest_sessions"] == 1
    assert result["travel_adoption_rate"] == 1.0
    assert result["substring"] is False  # 没有 gold answer 时不判对错
    assert set(result) >= {"answer", "abstained", "seconds", "f1", "evidence_chars"}


def test_summarize_keeps_skipped_arms_out_of_denominator() -> None:
    """被跳过的题不进分母，报告里单独记 skipped 数量。"""
    rows = [
        {"arms": {"mem0": {"skipped": True, "reason": "连不上"}}},
        {
            "arms": {
                "mem0": {
                    "abstained": False,
                    "evidence_recall": None,
                    "substring": True,
                    "f1": 1.0,
                    "seconds": 0.2,
                    "prompt_tokens": 5,
                }
            }
        },
    ]

    summary = summarize(rows, "mem0")

    assert summary["task_count"] == 1
    assert summary["skipped_count"] == 1
    assert summary["answer_accuracy"] == 1.0
    assert summary["skipped_reasons"] == ["连不上"]


def test_external_arms_are_declared() -> None:
    """外部臂名字固定，控制台与命令行共用同一份清单。"""
    assert EXTERNAL_ARMS == ("mem0", "memobase")
