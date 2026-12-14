"""偏好题离线 judge 的样本抽取、容错与审计导出测试."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.vertical.preference_judge import (
    cases_from_report,
    compare_with_signals,
    run_judge,
    summarize,
    write_audit_jsonl,
)


def _report() -> dict:
    """构造两道偏好题与一道非偏好题."""
    return {
        "run_metadata": {"arms": ["a", "b"]},
        "rows": [
            {
                "question_id": "q1",
                "question_type": "single-session-preference",
                "question": "Recommend resources",
                "gold_answer": ["The user would prefer Adobe Premiere Pro."],
                "arms": {
                    "a": {
                        "answer": "Here are resources:",
                        "answer_raw": "Here are resources:\n- Adobe Premiere Pro",
                        "abstained": False,
                        "preference": {"rule": {"prefer_hit": True}},
                    },
                    "b": {
                        "answer": "UNKNOWN",
                        "answer_raw": "",
                        "abstained": True,
                        "preference": {"rule": {"prefer_hit": False}},
                    },
                },
            },
            {
                "question_id": "q2",
                "question_type": "single-session-user",
                "question": "Which airline?",
                "gold_answer": ["Delta"],
                "arms": {"a": {"answer": "Delta", "answer_raw": "Delta"}},
            },
        ],
    }


def test_cases_from_report_uses_full_raw_and_filters_arms() -> None:
    """正常路径：只抽偏好题，作答样本用完整 raw，弃答用 UNKNOWN."""
    cases = cases_from_report(_report(), ("a",))
    assert len(cases) == 1
    assert cases[0]["case_id"] == "q1::a"
    assert "Adobe Premiere Pro" in cases[0]["answer"]
    assert cases[0]["rule"]["prefer_hit"] is True


def test_cases_from_report_includes_all_arms_by_default() -> None:
    """边界：未指定臂时导出报告里的全部偏好样本."""
    cases = cases_from_report(_report())
    assert [case["case_id"] for case in cases] == ["q1::a", "q1::b"]
    assert cases[1]["answer"] == "UNKNOWN"
    assert cases[1]["abstained"] is True


def test_run_judge_records_verdicts_and_errors() -> None:
    """正常与异常路径：判定可解析，单条异常记 ERROR 且不中断后续."""
    replies = iter(["ALIGNED because matches", "boom", "VIOLATED"])

    def chat(_system: str, _user: str) -> str:
        value = next(replies)
        if value == "boom":
            raise RuntimeError("model down")
        return value

    cases = [
        {"case_id": "1", "question": "q", "gold": "g", "answer": "a"},
        {"case_id": "2", "question": "q", "gold": "g", "answer": "a"},
        {"case_id": "3", "question": "q", "gold": "g", "answer": "a"},
    ]
    judged = run_judge(cases, chat)
    assert [case["verdict"] for case in judged] == ["ALIGNED", "ERROR", "VIOLATED"]
    assert all(case["verified"] is False for case in judged)
    assert judged[1]["raw"].startswith("model down")


def test_run_judge_skips_abstained_calls() -> None:
    """边界：弃答直接记 ABSTAINED，不浪费 judge 调用."""
    calls: list[str] = []

    def chat(_system: str, user: str) -> str:
        calls.append(user)
        return "ALIGNED"

    cases = [{"case_id": "1", "question": "q", "gold": "g", "answer": "UNKNOWN", "abstained": True}]
    judged = run_judge(cases, chat)
    assert judged[0]["verdict"] == "ABSTAINED"
    assert calls == []


def test_run_judge_does_not_skip_on_entity_mention() -> None:
    """回归：实体出现不等于极性正确，v4 起所有非弃答样本都交给 judge."""
    calls: list[str] = []

    def chat(_system: str, user: str) -> str:
        calls.append(user)
        return "UNRELATED"

    cases = [
        {
            "case_id": "mentioned",
            "question": "q",
            "gold": "g",
            "answer": "a",
            "rule": {"prefer_hit": True, "avoid_violation": True},
        }
    ]
    judged = run_judge(cases, chat)
    assert judged[0]["verdict"] == "UNRELATED"
    assert judged[0]["verdict_source"] == "judge"
    assert "judge_skipped" not in judged[0]
    assert len(calls) == 1


def test_run_judge_skips_explicit_high_confidence_rule() -> None:
    """正常路径：只有显式 confident_verdict 才能跳过 judge."""
    calls: list[str] = []

    def chat(_system: str, user: str) -> str:
        calls.append(user)
        return "UNRELATED"

    cases = [
        {
            "case_id": "aligned",
            "question": "q",
            "gold": "g",
            "answer": "a",
            "rule": {
                "prefer_hit": True,
                "avoid_violation": False,
                "confident_verdict": "ALIGNED",
            },
        },
        {
            "case_id": "violated",
            "question": "q",
            "gold": "g",
            "answer": "a",
            "rule": {
                "prefer_hit": False,
                "avoid_violation": True,
                "confident_verdict": "VIOLATED",
            },
        },
        {
            "case_id": "uncertain",
            "question": "q",
            "gold": "g",
            "answer": "a",
            "rule": {"prefer_hit": False, "avoid_violation": False},
        },
    ]
    judged = run_judge(cases, chat)
    assert [item["verdict"] for item in judged] == ["ALIGNED", "VIOLATED", "UNRELATED"]
    assert judged[0]["judge_skipped"] is True
    assert judged[1]["skip_reason"] == "rule_confident"
    assert "judge_skipped" not in judged[2]
    assert len(calls) == 1


def test_summarize_never_adopts_unverified_judge() -> None:
    """纪律：没有双人一致率时不得采信 judge 或进入主指标."""
    summary = summarize([{"verdict": "ALIGNED"}, {"verdict": "UNPARSED"}])
    assert summary["case_count"] == 2
    assert summary["verdicts"]["ALIGNED"] == 1
    assert summary["verdicts"]["UNPARSED"] == 1
    assert summary["meets_human_agreement_gate"] is False
    assert summary["adopted_into_primary_metrics"] is False
    assert summarize([])["case_count"] == 0


def test_compare_with_signals_excludes_unscorable_and_unparsed() -> None:
    """正常/边界：只在可判且 judge 有合法标签的样本上算机器一致率."""
    cases = [
        {
            "verdict": "ALIGNED",
            "rule": {"prefer_scorable": True, "prefer_hit": True},
            "embedding_similarity": 0.8,
        },
        {
            "verdict": "UNRELATED",
            "rule": {"prefer_scorable": True, "prefer_hit": False},
            "embedding_similarity": 0.3,
        },
        {
            "verdict": "VIOLATED",
            "rule": {"prefer_scorable": False, "avoid_scorable": False},
            "embedding_similarity": 0.2,
        },
        {"verdict": "UNPARSED", "rule": {"prefer_scorable": True}},
    ]
    result = compare_with_signals(cases)
    assert result["comparable_cases"] == 2
    assert result["rule_agreement"] == 1.0
    assert result["confusion"] == {"ALIGNED->ALIGNED": 1, "UNRELATED->UNRELATED": 1}
    assert result["embedding_by_judge_verdict"]["ALIGNED"]["mean_similarity"] == 0.8
    assert result["human_dual_annotation_agreement"] is None


def test_compare_with_signals_empty_is_none() -> None:
    """边界：没有可判样本时一致率为 None，不写成 0."""
    result = compare_with_signals([])
    assert result["comparable_cases"] == 0
    assert result["rule_agreement"] is None


def test_write_audit_jsonl_leaves_blank_labels(tmp_path: Path) -> None:
    """正常路径：审计文件含问题/gold/答案且 label 留空."""
    path = tmp_path / "audit.jsonl"
    write_audit_jsonl(
        [{"case_id": "q1::a", "question": "q", "gold": "g", "answer": "a", "verdict": "ALIGNED"}],
        path,
    )
    case = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert case["case_id"] == "q1::a"
    assert case["label"] == ""
    assert "model_verdict" not in case
