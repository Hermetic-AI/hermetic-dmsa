"""冻结证据重放与 judge 一致率审计的正常、异常与边界行为."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.vertical.answer_replay import extract_answer_tail, load_evidence, replay_line
from benchmarks.vertical.judge_audit import export_cases
from benchmarks.vertical.replay_compare import compare, markdown, parse_spec


def _line(**overrides: object) -> dict[str, object]:
    """构造一条冻结证据."""
    base = {
        "question_id": "q1",
        "question_type": "single-session-user",
        "arm": "sparse_evidence",
        "question": "Which airline do I prefer?",
        "gold_answer": ["Delta"],
        "evidence": "[evidence 1]\n[2026-02-02 09:00] user: I always fly Delta.",
    }
    base.update(overrides)
    return base


def _chat(answer: str):
    """返回固定回答的假模型调用."""

    def call(prompt: str) -> dict[str, object]:
        return {"answer": answer, "seconds": 0.1, "prompt_tokens": 10, "eval_tokens": 3}

    return call


def test_replay_line_scores_frozen_evidence() -> None:
    """正常路径：冻结证据 + 模型回答 → 判分，且不产生检索指标."""
    result = replay_line(_line(), _chat("Delta"))
    assert result["substring"] is True
    assert result["abstained"] is False
    assert result["evidence_recall"] is None
    assert result["evidence_chars"] > 0


def test_replay_line_marks_unknown_as_abstain() -> None:
    """边界：模型答 UNKNOWN 时必须记为弃答."""
    result = replay_line(_line(), _chat("UNKNOWN"))
    assert result["abstained"] is True
    assert result["substring"] is False


def test_replay_line_adds_preference_rule_score() -> None:
    """正常路径：偏好题额外产出规则判分."""
    line = _line(
        question_type="single-session-preference",
        gold_answer=[
            "The user would prefer Adobe Premiere Pro. They may not prefer Final Cut Pro."
        ],
    )
    result = replay_line(line, _chat("Use Adobe Premiere Pro."))
    assert result["preference"]["rule"]["prefer_hit"] is True
    assert result["preference"]["rule"]["avoid_violation"] is False


def test_replay_line_rejects_missing_fields() -> None:
    """异常路径：缺字段的证据行必须报错并指出字段."""
    with pytest.raises(ValueError, match="missing fields"):
        replay_line({"question_id": "q"}, _chat("x"))


def test_replay_line_rejects_unknown_extraction() -> None:
    """异常路径：未知抽取口径必须报错，避免静默换口径."""
    with pytest.raises(ValueError, match="unknown extraction"):
        replay_line(_line(), _chat("Delta"), extraction="middle")


def test_extract_answer_tail_prefers_answer_marker() -> None:
    """正常路径：思考型输出优先取最后一次 Answer 标记后的内容."""
    raw = "Let me analyze.\nEvidence 1 says ...\nAnswer: Delta\nExtra noise"
    assert extract_answer_tail(raw) == "Delta"
    assert extract_answer_tail("Final answer: 45 minutes each way") == "45 minutes each way"


def test_extract_answer_tail_falls_back_to_last_line() -> None:
    """边界：没有标记时取最后一个非空行；空输入返回空串."""
    assert extract_answer_tail("reasoning\nmore reasoning\nDelta") == "Delta"
    assert extract_answer_tail("   \n  ") == ""


def test_extract_answer_tail_drops_think_block() -> None:
    """正常路径：思考段里的 Answer 标记不得污染最终答案."""
    raw = (
        'The excerpt says "with? Answer:" - but it does not answer.\n'
        "Therefore I should reply UNKNOWN.\n</think>\n\nUNKNOWN"
    )
    assert extract_answer_tail(raw) == "UNKNOWN"
    assert extract_answer_tail("reasoning</thinking>\n45 minutes") == "45 minutes"


def test_replay_line_tail_extraction_scores_reasoning_output() -> None:
    """正常路径：tail 口径能把"先推理后回答"的输出判对."""
    raw = "Let me check the excerpts.\nThe user said 45 minutes.\nAnswer: 45 minutes each way"
    first = replay_line(_line(gold_answer=["45 minutes each way"]), _chat(raw))
    tail = replay_line(
        _line(gold_answer=["45 minutes each way"]), _chat(raw), extraction="tail"
    )
    assert first["substring"] is False
    assert tail["substring"] is True


def test_replay_line_force_answer_counts_unknown_as_attempt() -> None:
    """边界：强制作答模式下 UNKNOWN 也进作答分母，避免选择效应."""
    result = replay_line(
        _line(gold_answer=["Target"]),
        _chat("UNKNOWN"),
        force_answer=True,
    )
    assert result["abstained"] is False
    assert result["substring"] is False


def test_load_evidence_skips_blank_lines(tmp_path: Path) -> None:
    """边界：空行必须被跳过，UTF-8 BOM 必须兼容."""
    path = tmp_path / "evidence.jsonl"
    path.write_text("\ufeff" + json.dumps(_line()) + "\n\n", encoding="utf-8")
    assert len(load_evidence(path)) == 1


def test_export_cases_only_exports_preference_rows(tmp_path: Path) -> None:
    """正常路径：只导出偏好题，并带上模型判定占位."""
    report = {
        "rows": [
            {
                "question_id": "q1",
                "question_type": "single-session-preference",
                "question": "Recommend resources",
                "gold_answer": ["The user would prefer X."],
                "arms": {
                    "sparse_evidence": {
                        "answer": "Try X",
                        "answer_raw": "Try X\n- recommended X for advanced users",
                    }
                },
            },
            {
                "question_id": "q2",
                "question_type": "single-session-user",
                "question": "Which airline?",
                "gold_answer": ["Delta"],
                "arms": {"sparse_evidence": {"answer": "Delta"}},
            },
        ]
    }
    results = tmp_path / "results.json"
    results.write_text(json.dumps(report), encoding="utf-8")
    output = tmp_path / "cases.jsonl"
    assert export_cases(results, output) == 1
    case = json.loads(output.read_text(encoding="utf-8").splitlines()[0])
    assert case["case_id"] == "q1::sparse_evidence"
    assert case["label"] == ""
    assert "advanced users" in case["answer"]


def test_export_cases_without_preference_rows(tmp_path: Path) -> None:
    """边界：没有偏好题时导出 0 条且文件为空."""
    results = tmp_path / "results.json"
    results.write_text(json.dumps({"rows": []}), encoding="utf-8")
    output = tmp_path / "cases.jsonl"
    assert export_cases(results, output) == 0
    assert output.read_text(encoding="utf-8") == ""


def test_prior_mode_removes_evidence_and_uses_prior_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：prior 模式即使输入有证据也必须清空，并切换系统提示."""
    from benchmarks.vertical import replay_compare

    captured: list[dict[str, str]] = []

    def fake_ollama(_url: str, _model: str, prompt: str, **kwargs: object) -> dict:
        captured.append({"prompt": prompt, "system": str(kwargs.get("system"))})
        return {"answer": "UNKNOWN", "seconds": 0.1}

    monkeypatch.setattr(replay_compare, "ask_ollama", fake_ollama)
    spec = parse_spec(
        '{"label":"prior","model":"m","base_url":"u","protocol":"ollama",'
        '"prompt_mode":"prior"}'
    )
    line = _line()
    line["evidence"] = "[evidence 1]\nsecret answer"
    run = replay_compare.run_spec([line], spec)
    assert "secret answer" not in captured[0]["prompt"]
    assert "Question:" in captured[0]["prompt"]
    assert "general world knowledge" in captured[0]["system"]
    assert run["prompt_mode"] == "prior"


def test_strict_unknown_mode_uses_separate_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：强化 UNKNOWN 模式不能复用默认或强制作答提示."""
    from benchmarks.vertical import replay_compare

    captured: list[str] = []

    def fake_ollama(_url: str, _model: str, _prompt: str, **kwargs: object) -> dict:
        captured.append(str(kwargs.get("system")))
        return {"answer": "UNKNOWN", "seconds": 0.1}

    monkeypatch.setattr(replay_compare, "ask_ollama", fake_ollama)
    spec = parse_spec(
        '{"label":"strict","model":"m","base_url":"u","protocol":"ollama",'
        '"prompt_mode":"strict_unknown"}'
    )
    run = replay_compare.run_spec([_line()], spec)
    assert "explicitly support" in captured[0]
    assert run["prompt_mode"] == "strict_unknown"
    assert run["metrics"]["overall"]["sparse_evidence"]["abstain_rate"] == 1.0


def test_embed_system_in_prompt_supports_template_without_system_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：无 system 模板的模型也能在 user 文本收到完整指令."""
    from benchmarks.vertical import replay_compare

    captured: list[dict[str, str]] = []

    def fake_ollama(_url: str, _model: str, prompt: str, **kwargs: object) -> dict:
        captured.append({"prompt": prompt, "system": str(kwargs.get("system"))})
        return {"answer": "UNKNOWN", "seconds": 0.1}

    monkeypatch.setattr(replay_compare, "ask_ollama", fake_ollama)
    spec = parse_spec(
        '{"label":"embedded","model":"m","base_url":"u","protocol":"ollama",'
        '"prompt_mode":"strict_unknown","embed_system_in_prompt":true}'
    )
    run = replay_compare.run_spec([_line()], spec)
    assert captured[0]["prompt"].startswith("Instructions: You answer questions")
    assert "explicitly support" in captured[0]["prompt"]
    assert run["embed_system_in_prompt"] is True


def _run(label: str, accuracy: float) -> dict[str, object]:
    """构造一个假的多模型重放结果."""
    return {
        "spec": {"label": label, "model": label, "protocol": "ollama"},
        "extraction": "first_line",
        "max_tokens": 128,
        "record_count": 2,
        "error_count": 0,
        "wall_seconds": 1.0,
        "metrics": {
            "overall": {
                "sparse_evidence": {
                    "task_count": 2,
                    "answered_rate": 1.0,
                    "abstain_rate": 0.0,
                    "answer_accuracy": accuracy,
                    "end_to_end_accuracy": accuracy,
                    "mean_f1": accuracy,
                    "mean_seconds": 1.2,
                }
            }
        },
    }


def test_compare_and_markdown_shape() -> None:
    """正常路径：每个模型每个臂一行，Markdown 含两个模型."""
    runs = [_run("m1", 0.5), _run("m2", 0.25)]
    table = compare(runs)
    assert len(table) == 2
    assert {row["label"] for row in table} == {"m1", "m2"}
    assert table[0]["arm"] == "sparse_evidence"
    text = markdown(table, runs)
    assert "| m1 |" in text
    assert "| m2 |" in text
    assert "official_score" in text


def test_compare_with_empty_runs() -> None:
    """边界：没有运行时对比表为空，Markdown 仍可渲染."""
    assert compare([]) == []
    assert "Model comparison" in markdown([], [])
