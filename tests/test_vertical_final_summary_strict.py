"""强化 UNKNOWN 提示汇总的正常渲染与缺失输入测试."""

from __future__ import annotations

from benchmarks.vertical.final_summary_prompts import (
    embedded_prompt_section,
    prompt_delivery_blocks,
    strict_unknown_section,
)


def test_strict_unknown_section_shows_p_r_and_pair() -> None:
    """正常路径：弃答 P/R、误弃数量和同证据配对同时展示."""
    summary = {
        "strict_unknown_prompt_120": {
            "models": [
                {
                    "label": "strict",
                    "answered_rate": 0.5,
                    "abstain_rate": 0.5,
                    "answer_accuracy": 0.4,
                    "end_to_end_accuracy": 0.2,
                    "mean_f1": 0.25,
                }
            ],
            "evidence_splits": [
                {
                    "label": "strict",
                    "autonomous_abstention": {
                        "abstain_precision": 0.7,
                        "abstain_recall": 0.8,
                        "correct_abstain_on_miss": 28,
                        "false_abstain_on_hit": 12,
                    },
                }
            ],
            "pair_vs_forced_4b": [
                {
                    "baseline": "4b",
                    "accuracy_delta": -0.05,
                    "same_evidence_sha256": True,
                    "substring": {"mcnemar_p_exact_two_sided": 0.2},
                }
            ],
        }
    }
    text = "\n".join(strict_unknown_section(summary))
    assert "| strict | 0.5 | 0.5 | 0.4 | 0.2 | 0.25 |" in text
    assert "P=0.7, R=0.8" in text
    assert "correct-on-miss=28, false-on-hit=12" in text
    assert "same-evidence-SHA=True" in text
    assert "not a pure prompt effect" in text


def test_strict_unknown_section_without_report_is_empty() -> None:
    """边界：未提供提示对照时不输出空表或伪造指标."""
    assert strict_unknown_section({}) == []
    assert strict_unknown_section({"strict_unknown_prompt_120": {}}) == []


def test_prompt_delivery_uses_only_first_forced_baseline() -> None:
    """回归：旧 forced 报告含 4B/8B 时不能生成两条误导性 4B 配对."""
    row = {
        "question_id": "q1",
        "question_type": "t",
        "arms": {"a": {"substring": False, "f1": 0.0}},
    }
    run = {
        "spec": {"label": "4b"},
        "metrics": {"overall": {"a": {}}},
        "rows": [row],
    }
    forced = {"runs": [run, {**run, "spec": {"label": "8b"}}]}
    strict = {
        "run_metadata": {"evidence_sha256": "same"},
        "runs": [{**run, "spec": {"label": "strict"}}],
    }
    strict_block, _ = prompt_delivery_blocks({"rows": []}, forced, strict, None, None)
    pairs = strict_block["pair_vs_forced_4b"]
    assert len(pairs) == 1
    assert pairs[0]["baseline"] == "4b"


def test_embedded_section_warns_about_dropped_system() -> None:
    """异常溯源：prompt-only 模板必须在报告中显式警告."""
    summary = {
        "embedded_prompt_controls_120": {
            "controls": {
                "models": [{"label": "e", "prompt_mode": "strict_unknown"}]
            },
            "provenance": {
                "models": {
                    "bad:4b": {
                        "system_role_rendered": False,
                        "template_chars": 13,
                    }
                }
            },
        }
    }
    text = "\n".join(embedded_prompt_section(summary))
    assert "| e | strict_unknown |" in text
    assert "WARNING: `bad:4b`" in text
    assert "were dropped" in text
    assert embedded_prompt_section({}) == []
