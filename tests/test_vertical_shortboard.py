"""短板报告构建的正常、异常与边界测试."""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.vertical.shortboard import build, render_markdown

FOCUS = "single-session-preference"
OTHER = "temporal-reasoning"

R5_BY_TYPE = {
    FOCUS: {"sparse": 0.3, "hybrid": 0.75},
    OTHER: {"sparse": 0.8, "hybrid": 0.9},
}
E2E_BY_TYPE = {
    FOCUS: {"sparse": 0.25, "hybrid": 0.5},
    OTHER: {"sparse": 0.5, "hybrid": 0.75},
}


def _retrieval(types: tuple[str, ...]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    by_type: dict[str, Any] = {}
    for question_type in types:
        values = R5_BY_TYPE[question_type]
        by_type[question_type] = {
            "sparse": {"recall_any@5": values["sparse"]},
            "hybrid": {"recall_any@5": values["hybrid"]},
        }
        for index in range(2):
            win = index == 0
            rows.append(
                {
                    "question_id": f"q-{question_type}-{index}",
                    "question_type": question_type,
                    "arms": {
                        "sparse": {
                            "recall_any": {"1": False, "5": win},
                            "recall_all": {"5": False},
                        },
                        "hybrid": {
                            "recall_any": {"1": win, "5": True},
                            "recall_all": {"5": win},
                        },
                    },
                }
            )
    return {
        "run_metadata": {"embedder": {"kind": "tei"}, "record_count": len(rows)},
        "metrics": {
            "overall": {
                "sparse": {
                    "recall_any@1": 0.4,
                    "recall_any@5": 0.7,
                    "recall_all@5": 0.3,
                    "mrr": 0.5,
                    "mean_search_ms": 2.0,
                },
                "hybrid": {
                    "recall_any@1": 0.6,
                    "recall_any@5": 0.95,
                    "recall_all@5": 0.5,
                    "mrr": 0.8,
                    "mean_search_ms": 3.0,
                },
            },
            "by_question_type": by_type,
        },
        "rows": rows,
    }


def _hybrid_qa(types: tuple[str, ...]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    by_type: dict[str, Any] = {}
    for question_type in types:
        values = E2E_BY_TYPE[question_type]
        by_type[question_type] = {
            "hybrid_evidence": {
                "answered_rate": 1.0,
                "end_to_end_accuracy": values["hybrid"],
                "mean_f1": 0.4,
                "preference": {
                    "task_count": 30,
                    "prefer_hit_rate": 0.3,
                    "prefer_hit_rate_scorable_only": 0.5625,
                    "avoid_violation_rate": 0.0,
                    "avoid_violation_rate_scorable_only": 0.0,
                },
            }
        }
        for index in range(2):
            rows.append(
                {
                    "question_id": f"q-{question_type}-{index}",
                    "question_type": question_type,
                    "gold_answer": ["42"],
                    "arms": {
                        "hybrid_evidence": {
                            "substring": index == 0,
                            "abstained": False,
                            "f1": 0.8 if index == 0 else 0.0,
                        }
                    },
                }
            )
    return {
        "run_metadata": {"evidence_sha256": "abc"},
        "runs": [
            {
                "spec": {"label": "qwen3-hybrid"},
                "record_count": len(rows),
                "error_count": 0,
                "wall_seconds": 1.0,
                "prompt_mode": "memory",
                "metrics": {
                    "overall": {
                        "hybrid_evidence": {
                            "answered_rate": 1.0,
                            "answer_accuracy": 0.5,
                            "end_to_end_accuracy": 0.5,
                            "mean_f1": 0.4,
                        }
                    },
                    "by_question_type": by_type,
                },
                "rows": rows,
            }
        ],
    }


def _qa_v2(types: tuple[str, ...]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    by_type: dict[str, Any] = {}
    for question_type in types:
        values = E2E_BY_TYPE[question_type]
        by_type[question_type] = {
            "sparse_evidence": {
                "answered_rate": 1.0,
                "end_to_end_accuracy": values["sparse"],
                "mean_f1": 0.2,
                "preference": {
                    "task_count": 30,
                    "prefer_hit_rate": 0.1333,
                    "prefer_hit_rate_scorable_only": 0.25,
                    "avoid_violation_rate": 0.0,
                    "avoid_violation_rate_scorable_only": 0.0,
                },
            }
        }
        for index in range(2):
            rows.append(
                {
                    "question_id": f"q-{question_type}-{index}",
                    "question_type": question_type,
                    "gold_answer": ["42"],
                    "arms": {
                        "sparse_evidence": {
                            "substring": False,
                            "abstained": False,
                            "f1": 0.0,
                        }
                    },
                }
            )
    return {
        "run_metadata": {"arms": ["sparse_evidence"]},
        "metrics": {
            "overall": {
                "sparse_evidence": {
                    "answered_rate": 1.0,
                    "answer_accuracy": 0.25,
                    "end_to_end_accuracy": 0.25,
                    "mean_f1": 0.2,
                }
            },
            "by_question_type": by_type,
        },
        "rows": rows,
    }


def test_build_reports_default_config_and_shortboard() -> None:
    """正常路径：默认检索配置证据与 focus 题型短板都落在报告里."""
    types = (FOCUS, OTHER)
    report = build(_retrieval(types), _hybrid_qa(types), _qa_v2(types))
    assert report["official_score"] is None
    config = report["default_retrieval_config"]
    assert config["arm"] == "hybrid"
    assert config["retrieval_r5"] == {"sparse": 0.7, "hybrid": 0.95, "delta_pp": 25.0}
    assert config["end_to_end_accuracy"] == {
        "sparse_evidence": 0.25,
        "hybrid_evidence": 0.5,
        "delta_pp": 25.0,
    }
    assert config["paired_mcnemar_p"] is not None
    assert report["per_type_retrieval_r5"][FOCUS] == {
        "sparse": 0.3,
        "hybrid": 0.75,
        "delta_pp": 45.0,
    }
    short = report["shortboard"]
    assert short["question_type"] == FOCUS
    assert short["status"] == "present"
    assert short["r5_gap_to_best_type_pp"] == 15.0
    assert short["e2e_gap_to_best_type_pp"] == 25.0
    assert short["paired_mcnemar_p"] is not None
    assert short["preference"]["hybrid_evidence"]["prefer_hit_rate"] == 0.3
    assert short["preference"]["sparse_evidence"]["prefer_hit_rate"] == 0.1333
    assert "偏好题" in short["note"]
    text = render_markdown(report)
    assert "single-session-preference 短板" in text
    assert "默认检索配置：hybrid" in text
    assert "official_score" in text
    assert "prefer_hit_rate" in text


def test_build_requires_some_results() -> None:
    """异常路径：没有任何检索或问答结果时报错而不是输出空报告."""
    with pytest.raises(ValueError, match="没有可用"):
        build(None, None, {"rows": []})


def test_build_marks_focus_type_missing() -> None:
    """边界：输入里没有 focus 题型时标记 missing，不伪造短板数字."""
    types = (OTHER,)
    report = build(_retrieval(types), _hybrid_qa(types), _qa_v2(types))
    short = report["shortboard"]
    assert short["status"] == "missing_in_inputs"
    assert short["retrieval_r5"] == {}
    assert short["preference"] == {}
    assert short["r5_gap_to_best_type_pp"] is None
    assert short["e2e_gap_to_best_type_pp"] is None
    assert list(report["per_type_retrieval_r5"]) == [OTHER]
    text = render_markdown(report)
    assert "missing_in_inputs" in text
