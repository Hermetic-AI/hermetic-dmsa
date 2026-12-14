"""QA 端到端回答的 system 送达兼容测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical import qa_runner as runner
from benchmarks.vertical.qa_text import SYSTEM_PROMPT, build_prompt


def test_build_prompt_embeds_system_only_when_requested() -> None:
    """正常/边界：默认保持原 prompt，显式嵌入时指令位于证据之前."""
    assert build_prompt("Q", "E") == "Excerpts:\nE\n\nQuestion: Q\nAnswer:"
    embedded = build_prompt("Q", "E", SYSTEM_PROMPT)
    assert embedded.startswith(f"Instructions: {SYSTEM_PROMPT}")
    assert embedded.endswith("Question: Q\nAnswer:")


def test_run_arm_embeds_system_for_prompt_only_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：embed_system=True 时 user prompt 含 UNKNOWN 指令."""
    captured: list[dict[str, str]] = []

    def fake_ask(_url: str, _model: str, prompt: str, **kwargs: object) -> dict[str, object]:
        captured.append({"prompt": prompt, "system": str(kwargs.get("system"))})
        return {
            "answer": "UNKNOWN",
            "answer_raw": "UNKNOWN",
            "seconds": 0.1,
            "prompt_tokens": 10,
            "eval_tokens": 2,
        }

    class EmptyMemory:
        """不会被调用的空记忆替身."""

    monkeypatch.setattr(runner, "ask_ollama", fake_ask)
    record = {
        "question": "Q",
        "question_type": "single-session-user",
        "answer": ["A"],
    }
    result = runner.run_arm(
        "no_memory",
        record,
        {"plain": EmptyMemory()},  # type: ignore[arg-type]
        {},
        "scope",
        set(),
        ["A"],
        top_k=5,
        max_chars=100,
        ollama_url="http://x",
        model="m",
        gate_min_coverage=0.5,
        embed_system_in_prompt=True,
    )
    assert result["abstained"] is False
    assert captured[0]["prompt"].startswith("Instructions: ")
    assert "reply exactly: UNKNOWN" in captured[0]["prompt"]
    assert captured[0]["system"] == SYSTEM_PROMPT


def test_run_arm_user_only_omits_system_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：QA 编排层同时嵌入指令并省略 system role."""
    captured: list[dict[str, object]] = []

    def fake_ask(_url: str, _model: str, prompt: str, **kwargs: object) -> dict[str, object]:
        captured.append({"prompt": prompt, "system": kwargs.get("system")})
        return {
            "answer": "A",
            "answer_raw": "A",
            "seconds": 0.1,
            "prompt_tokens": 10,
            "eval_tokens": 2,
        }

    monkeypatch.setattr(runner, "ask_ollama", fake_ask)
    record = {"question": "Q", "question_type": "single-session-user", "answer": ["A"]}
    runner.run_arm(
        "no_memory",
        record,
        {},
        {},
        "scope",
        set(),
        ["A"],
        top_k=5,
        max_chars=100,
        ollama_url="http://x",
        model="m",
        gate_min_coverage=0.5,
        embed_system_in_prompt=True,
        send_system_role=False,
    )
    assert captured[0]["system"] is None
    assert str(captured[0]["prompt"]).startswith(f"Instructions: {SYSTEM_PROMPT}")
