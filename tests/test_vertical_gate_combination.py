"""组合弃答门的正常、异常与边界测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.gate_combination import build_report, evaluate_run
from benchmarks.vertical.gate_combination_metrics import (
    gate_decisions,
    point_metrics,
    signal_overlap,
)


def _answer(
    question_id: str,
    answer: str,
    *,
    correct: bool,
    recall: bool,
    raw: str | None = None,
) -> dict:
    """构造单题答案；默认 evidence_chars 与冻结证据保持一致."""
    return {
        "question_id": question_id,
        "question_type": "t",
        "question": "hotel preference",
        "gold_answer": ["Hotel"],
        "arms": {
            "hybrid_evidence": {
                "answer": answer,
                "answer_raw": answer if raw is None else raw,
                "abstained": False,
                "substring": correct,
                "f1": float(correct),
                "evidence_recall": recall,
                "evidence_chars": 31,
            }
        },
    }


def _report(rows: list[dict]) -> dict:
    """构造单 run 报告."""
    return {
        "run_metadata": {"evidence_sha256": "sha"},
        "runs": [
            {
                "spec": {"label": "m", "model": "m"},
                "metrics": {"overall": {"hybrid_evidence": {}}},
                "prompt_mode": "answer_anyway",
                "force_answer": True,
                "system_delivery": "embedded_user_only",
                "system_prompt_sha256": "sys",
                "stop_at_newline": True,
                "max_tokens": 128,
                "num_ctx": 4096,
                "record_count": len(rows),
                "error_count": 0,
                "rows": rows,
            }
        ],
    }


def _dump(question_id: str, score: float, *, recall: bool) -> dict:
    """构造与 evidence_chars=20 对应的 hits 转储."""
    return {
        "question_id": question_id,
        "question": "hotel preference",
        "question_type": "t",
        "arm": "hybrid",
        "ranked": ["gold"] if recall else ["other"],
        "gold_session_ids": ["gold"],
        "hits": [{"score": score, "content": "x" * 18}],
    }


def _evaluate(rows: list[dict], dumps: list[dict]) -> dict:
    """用固定先验阈值评估单模型."""
    return evaluate_run(
        _report(rows), dumps, source_arm="hybrid_evidence", dump_arm="hybrid",
        evidence_rows=None, coverage_threshold=0.5, score_threshold=0.1,
        max_chars=1200,
    )


def test_or_and_and_overlap_are_distinct() -> None:
    """正常路径：OR 放大拦截，AND 只拦截双重信号，base 弃答始终保留."""
    decisions = gate_decisions(base=False, coverage=True, score=False, unknown=True)
    assert decisions["coverage_or_model"] is True
    assert decisions["coverage_and_model"] is True
    assert decisions["score_or_model"] is True
    assert decisions["score_and_model"] is False
    forced = gate_decisions(base=True, coverage=False, score=False, unknown=False)
    assert all(forced.values())


def test_unknown_empty_and_substantive_miss_are_counted_separately() -> None:
    """边界：UNKNOWN 与空白回答不能冒充实质作答或正确规则弃答."""
    rows = [
        _answer("unknown", "UNKNOWN", correct=False, recall=False),
        _answer("empty", "", correct=False, recall=False, raw=" "),
        _answer("wrong", "Delta", correct=False, recall=False),
        _answer("hit-correct", "Hotel", correct=True, recall=True),
    ]
    dumps = [
        _dump("unknown", 0.01, recall=False),
        _dump("empty", 0.9, recall=False),
        _dump("wrong", 0.9, recall=False),
        _dump("hit-correct", 0.9, recall=True),
    ]
    model = _evaluate(rows, dumps)
    gates = model["gates"]
    assert gates["model_unknown"]["abstain_cases"] == 1
    assert gates["model_unknown"]["uncredited_unknown_on_miss"] == 0
    assert gates["model_unknown"]["substantive_answer_on_miss"] == 1
    assert gates["saved_answers"]["empty_on_miss"] == 1
    assert gates["saved_answers"]["substantive_answer_on_miss"] == 1
    assert gates["coverage_gate"]["abstain_cases"] >= 1
    overlap = model["signal_overlap"]
    assert overlap["miss_cases"] == 3
    assert overlap["on_miss"]["unknown"] == 1


def test_frozen_evidence_question_and_length_are_verified() -> None:
    """异常路径：冻结证据可校验题目和实际字符数，防止错接证据."""
    row = _answer("q1", "Hotel", correct=True, recall=True)
    dump = _dump("q1", 0.9, recall=True)
    evidence = [
        {"question_id": "q1", "arm": "hybrid_evidence", "question": "hotel preference",
         "evidence": "x" * 31}
    ]
    result = evaluate_run(
        _report([row]), [dump], source_arm="hybrid_evidence", dump_arm="hybrid",
        evidence_rows=evidence, coverage_threshold=0.5, score_threshold=0.1,
        max_chars=1200,
    )
    assert result["record_count"] == 1
    bad = [dict(evidence[0], evidence="different")]
    with pytest.raises(VerticalEvalError, match="evidence length mismatch"):
        evaluate_run(
            _report([row]), [dump], source_arm="hybrid_evidence", dump_arm="hybrid",
            evidence_rows=bad, coverage_threshold=0.5, score_threshold=0.1,
            max_chars=1200,
        )


def test_missing_dump_recall_mismatch_and_duplicate_ids_fail() -> None:
    """异常路径：缺检索、召回冲突、重复题都不能静默汇总."""
    row = _answer("q1", "Hotel", correct=True, recall=False)
    with pytest.raises(VerticalEvalError, match="missing answer or retrieval dump"):
        _evaluate([row], [])
    dump = _dump("q1", 0.9, recall=True)
    with pytest.raises(VerticalEvalError, match="QA/dump recall mismatch"):
        _evaluate([row], [dump])
    duplicate = _report([row, row])
    with pytest.raises(VerticalEvalError, match="duplicate QA row"):
        evaluate_run(
            duplicate, [_dump("q1", 0.9, recall=False)],
            source_arm="hybrid_evidence", dump_arm="hybrid", evidence_rows=None,
            coverage_threshold=0.5, score_threshold=0.1, max_chars=1200,
        )


def test_build_report_rejects_bad_threshold_and_tracks_question_sets() -> None:
    """边界：非法覆盖阈值拒绝；跨模型题目集合一致性显式记录."""
    with pytest.raises(VerticalEvalError, match="coverage_threshold"):
        build_report(
            [_report([])], [], source_arm="a", dump_arm="hybrid", evidence_rows=None,
            evidence_sha256=None, coverage_threshold=1.5,
            score_threshold=0.1, max_chars=1200,
        )
    with pytest.raises(VerticalEvalError, match="at least one QA report"):
        build_report(
            [], [], source_arm="a", dump_arm="hybrid", evidence_rows=None,
            evidence_sha256=None, coverage_threshold=0.5,
            score_threshold=0.1, max_chars=1200,
        )
    with pytest.raises(VerticalEvalError, match="max_chars"):
        build_report(
            [_report([])], [], source_arm="a", dump_arm="hybrid", evidence_rows=None,
            evidence_sha256=None, coverage_threshold=0.5,
            score_threshold=0.1, max_chars=0,
        )
    signals = {"q1": {"recall": False, "coverage": True, "score": False, "unknown": True}}
    overlap = signal_overlap(signals)
    assert overlap["on_miss"]["coverage_and_unknown"] == 1
    assert overlap["on_miss"]["score_and_unknown"] == 0


def test_point_metrics_without_misses_and_empty_rows_are_none() -> None:
    """边界：无 miss 或无行时比例为 None，不伪造 0 或除零."""
    row = _answer("q1", "Hotel", correct=True, recall=True)
    evaluated = _evaluate([row], [_dump("q1", 0.9, recall=True)])
    assert evaluated["gates"]["saved_answers"]["evidence_miss_cases"] == 0
    assert evaluated["gates"]["saved_answers"]["substantive_answer_rate_on_miss"] is None
    empty = point_metrics([], "a", {}, {}, {})
    assert empty["task_count"] == 0
    assert empty["abstain_precision"] is None
    assert empty["substantive_answer_rate_on_miss"] is None


def test_record_count_gold_and_decoding_metadata_are_checked() -> None:
    """异常边界：缺行、gold 错接和未知 stop 元数据不能静默通过."""
    row = _answer("q1", "Hotel", correct=True, recall=True)
    report = _report([row])
    report["runs"][0]["record_count"] = 2
    with pytest.raises(VerticalEvalError, match="record_count"):
        evaluate_run(
            report, [_dump("q1", 0.9, recall=True)],
            source_arm="hybrid_evidence", dump_arm="hybrid", evidence_rows=None,
            coverage_threshold=0.5, score_threshold=0.1, max_chars=1200,
        )
    bad_gold = _dump("q1", 0.9, recall=True)
    bad_gold["gold_answer"] = ["Other"]
    with pytest.raises(VerticalEvalError, match="gold_answer mismatch"):
        _evaluate([row], [bad_gold])
    report = _report([row])
    del report["runs"][0]["stop_at_newline"]
    block = build_report(
        [report], [_dump("q1", 0.9, recall=True)],
        source_arm="hybrid_evidence", dump_arm="hybrid", evidence_rows=None,
        evidence_sha256="sha", coverage_threshold=0.5, score_threshold=0.1,
        max_chars=1200,
    )
    assert block["models"][0]["stop_at_newline"] is None
    assert block["same_stop_at_newline"] is False


def test_cross_report_evidence_sha_mismatch_is_rejected() -> None:
    """异常路径：声明了冻结证据 SHA 时，报告不一致必须硬失败."""
    row = _answer("q1", "Hotel", correct=True, recall=True)
    with pytest.raises(VerticalEvalError, match="evidence SHA"):
        build_report(
            [_report([row])], [_dump("q1", 0.9, recall=True)],
            source_arm="hybrid_evidence", dump_arm="hybrid", evidence_rows=None,
            evidence_sha256="different", coverage_threshold=0.5,
            score_threshold=0.1, max_chars=1200,
        )
