"""多数据集执行器的正常、异常与边界行为（用假模型调用，不触网）."""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.multi_run import build_prompt, evaluate_record, parse_option

Answer = dict[str, Any]


def _ask(answer: str, verdict: str = "CORRECT") -> Any:
    def ask(base_url: str, model: str, prompt: str, **kwargs: Any) -> Answer:
        if prompt.rstrip().endswith("Verdict:"):
            return {"answer": verdict, "seconds": 0.01, "prompt_tokens": 3, "eval_tokens": 1}
        return {"answer": answer, "seconds": 0.01, "prompt_tokens": 11, "eval_tokens": 2}

    return ask


def _record(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "question_id": "q1",
        "question_type": "single-session-user",
        "question": "我是学什么专业毕业的？",
        "question_date": "2023/05/30 (Tue) 23:40",
        "answer": "工商管理",
        "answer_session_ids": ["s1"],
        "haystack_session_ids": ["s1", "s2"],
        "haystack_dates": ["2023/05/20 (Sat) 02:21", "2023/05/21 (Sun) 03:24"],
        "haystack_sessions": [
            [{"role": "user", "content": "我学的是工商管理专业。"}],
            [{"role": "user", "content": "今天天气不错。"}],
        ],
    }
    record.update(overrides)
    return record


def _evaluate(record: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "arms": ("no_memory", "sparse_evidence"),
        "top_k": 5,
        "max_chars": 400,
        "ollama_url": "http://127.0.0.1:11434",
        "model": "fake",
        "ask": _ask("工商管理"),
    }
    params.update(kwargs)
    return evaluate_record(record, **params)


def test_build_prompt_variants() -> None:
    """正常路径：无证据只给问题；带选项时追加 Options 段."""
    assert build_prompt("问题", "") == "Question: 问题\nAnswer:"
    assert build_prompt("问题", "[evidence 1]\n正文").startswith("Excerpts:")
    mcq = build_prompt("问题", "", ["(a) x", "(b) y"])
    assert "Options:" in mcq
    assert "(b) y" in mcq


def test_parse_option_extracts_letter() -> None:
    """正常路径：括号字母优先，其次裸字母，取不到返回空串."""
    assert parse_option("Answer: (c) text") == "c"
    assert parse_option("b") == "b"
    assert parse_option("不知道") == ""


def test_no_memory_arm_scores_with_cjk() -> None:
    """正常路径：no_memory 臂无证据，中文答案在 CJK 判分下命中 gold."""
    row = _evaluate(_record(), use_cjk=True)
    arm = row["arms"]["no_memory"]
    assert arm["evidence_chars"] == 0
    assert arm["substring"] is True
    assert arm["evidence_recall"] is None or arm["evidence_recall"] is False
    assert row["n_sessions"] == 2
    assert row["has_session_gold"] is True


def test_sparse_arm_reports_session_recall() -> None:
    """正常路径：有会话级 gold 时 evidence_recall 必须是布尔值."""
    row = _evaluate(_record())
    arm = row["arms"]["sparse_evidence"]
    assert isinstance(arm["evidence_recall"], bool)
    assert arm["prompt_tokens"] == 11


def test_record_without_session_gold_reports_none() -> None:
    """边界：没有会话级 gold 的数据集 evidence_recall 必须是 None，不是 False."""
    row = _evaluate(_record(answer_session_ids=[]))
    assert row["arms"]["sparse_evidence"]["evidence_recall"] is None
    assert row["has_session_gold"] is False


def test_mcq_arm_scores_option_letter() -> None:
    """正常路径：选择题走选项字母匹配，且不调用 judge."""
    record = _record(
        options=["(a) 音乐制作", "(b) 随便", "(c) 工商管理", "(d) 都不对"],
        mcq_answer="c",
        question="我应该选哪个专业？",
    )
    row = _evaluate(record, arms=("no_memory",), use_judge=True, ask=_ask("(c)"))
    arm = row["arms"]["no_memory"]
    assert arm["mcq"] == {"predicted": "c", "gold": "c", "correct": True}
    assert "judge" not in arm


def test_judge_runs_for_free_form_answers() -> None:
    """正常路径：非选择题在 use_judge 打开时写入未标定 judge 判定."""
    row = _evaluate(_record(), arms=("no_memory",), use_judge=True, ask=_ask("工商管理"))
    judge = row["arms"]["no_memory"]["judge"]
    assert judge["verdict"] == "CORRECT"
    assert judge["verified"] is False
    assert row["arms"]["no_memory"]["judge_seconds"] >= 0.0


def test_gated_arm_abstains_on_irrelevant_evidence() -> None:
    """正常路径：证据与问题无关时 CJK 弃答门触发，模型不被调用."""
    record = _record(question="量子计算机的架构是什么？")
    row = _evaluate(
        record,
        arms=("sparse_evidence_gated",),
        use_cjk=True,
        ask=_ask("工商管理"),
    )
    arm = row["arms"]["sparse_evidence_gated"]
    assert arm["abstained"] is True
    assert arm["answer"] == "UNKNOWN"
    assert arm["seconds"] == 0.0


def test_unknown_arm_raises() -> None:
    """异常路径：未知臂必须抛 VerticalDatasetError."""
    with pytest.raises(VerticalDatasetError):
        _evaluate(_record(), arms=("not_an_arm",))
