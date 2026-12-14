"""端到端问答汇总指标（弃答口径与偏好遵循度）的正常、异常与边界行为."""

from __future__ import annotations

from benchmarks.vertical.qa_metrics import aggregate, summarize


def _arm_row(**overrides: object) -> dict[str, object]:
    """构造单臂单题的结果行."""
    base: dict[str, object] = {
        "abstained": False,
        "substring": True,
        "f1": 1.0,
        "seconds": 1.0,
        "prompt_tokens": 100,
        "evidence_recall": True,
    }
    base.update(overrides)
    return base


def _row(question_type: str, arm: str, values: dict[str, object]) -> dict[str, object]:
    """构造一行（单臂）."""
    return {"question_type": question_type, "arms": {arm: values}}


def test_summarize_computes_core_metrics() -> None:
    """正常路径：作答率、弃答率、两种准确率与平均耗时都要算对."""
    rows = [
        _row("t", "sparse_evidence", _arm_row()),
        _row("t", "sparse_evidence", _arm_row(substring=False, f1=0.0, evidence_recall=False)),
        _row("t", "sparse_evidence", _arm_row(abstained=True, substring=False, f1=0.0)),
    ]
    summary = summarize(rows, "sparse_evidence")
    assert summary["task_count"] == 3
    assert summary["answered_rate"] == 0.6667
    assert summary["abstain_rate"] == 0.3333
    assert summary["answer_accuracy"] == 0.5
    assert summary["end_to_end_accuracy"] == 0.3333
    assert summary["mean_seconds"] == 1.0
    assert summary["mean_prompt_tokens"] == 100.0


def test_summarize_abstain_precision_recall_and_fabrication() -> None:
    """正常路径：弃答精确率/召回率、未命中作答率与编造率分别计算."""
    rows = [
        _row("t", "a", _arm_row(abstained=True, evidence_recall=False)),
        _row("t", "a", _arm_row(abstained=False, evidence_recall=False, substring=False)),
        _row("t", "a", _arm_row(abstained=False, evidence_recall=False, substring=True)),
        _row("t", "a", _arm_row(abstained=True, evidence_recall=True)),
    ]
    summary = summarize(rows, "a")
    assert summary["abstain_precision"] == 0.5
    assert summary["abstain_recall"] == 0.3333
    assert summary["answer_rate_on_miss"] == 0.6667
    assert summary["wrong_answer_rate_on_miss"] == 0.3333
    assert summary["fabrication_rate_on_miss"] == 0.3333
    assert summary["correct_answer_on_miss"] == 1
    assert summary["correct_abstain_on_miss"] == 1
    assert summary["false_abstain_on_hit"] == 1
    assert summary["correct_abstain_and_answer"] == 2
    assert summary["safe_outcome_rate"] == 0.5


def test_summarize_preference_block() -> None:
    """正常路径：偏好题单独汇总规则命中、踩雷区、embedding 与未标定 judge."""
    rows = [
        _row(
            "single-session-preference",
            "a",
            _arm_row(
                preference={
                    "rule": {"prefer_hit": True, "avoid_violation": False},
                    "embedding_similarity": 0.8,
                    "judge": {"verdict": "ALIGNED"},
                }
            ),
        ),
        _row(
            "single-session-preference",
            "a",
            _arm_row(
                preference={
                    "rule": {"prefer_hit": False, "avoid_violation": True},
                    "embedding_similarity": 0.2,
                    "judge": {"verdict": "VIOLATED"},
                }
            ),
        ),
    ]
    block = summarize(rows, "a")["preference"]
    assert block["task_count"] == 2
    assert block["prefer_hit_rate"] == 0.5
    assert block["avoid_violation_rate"] == 0.5
    assert block["mean_embedding_similarity"] == 0.5
    assert block["embedding_ge_0_5"] == 0.5
    assert block["judge_verdicts_unverified"] == {"ALIGNED": 1, "VIOLATED": 1}


def test_scorable_only_rates_exclude_unextractable_gold() -> None:
    """边界：不可判的偏好题不得计为未命中，也不得计入可判分母."""
    rows = [
        _row(
            "single-session-preference",
            "a",
            _arm_row(
                preference={
                    "rule": {
                        "prefer_hit": True,
                        "prefer_all_entities_hit": True,
                        "prefer_entity_recall": 1.0,
                        "avoid_violation": False,
                        "prefer_scorable": True,
                        "avoid_scorable": False,
                    },
                    "embedding_similarity": 0.7,
                }
            ),
        ),
        _row(
            "single-session-preference",
            "a",
            _arm_row(
                preference={
                    "rule": {
                        "prefer_hit": False,
                        "prefer_all_entities_hit": False,
                        "prefer_entity_recall": None,
                        "avoid_violation": False,
                        "prefer_scorable": False,
                        "avoid_scorable": False,
                    }
                }
            ),
        ),
    ]
    block = summarize(rows, "a")["preference"]
    assert block["prefer_scorable_tasks"] == 1
    assert block["prefer_hit_rate_scorable_only"] == 1.0
    assert block["prefer_all_entities_hit_rate_scorable_only"] == 1.0
    assert block["mean_prefer_entity_recall"] == 1.0
    assert block["avoid_scorable_tasks"] == 0
    assert block["avoid_violation_rate_scorable_only"] is None
    # 全量口径仍然保留，便于审计"规则看不到的题"占多少。
    assert block["prefer_hit_rate"] == 0.5
    assert block["rule_binary_scorable_tasks"] == 1
    assert block["embedding_scorable_tasks"] == 1
    assert block["embedding_coverage"] == 0.5
    assert block["combined_scorable_tasks"] == 1
    assert block["combined_scorable_rate"] == 0.5


def test_content_coverage_has_separate_denominator_and_no_semantic_claim() -> None:
    """正常路径：内容词可判数、召回与雷区提及分别汇总，不并入实体分母."""
    rules = [
        {
            "prefer_hit": False,
            "avoid_violation": False,
            "prefer_scorable": False,
            "avoid_scorable": False,
            "prefer_content_scorable": True,
            "avoid_content_scorable": True,
            "prefer_content_hit": True,
            "prefer_content_all_terms_hit": False,
            "prefer_content_recall": 0.5,
            "avoid_content_hit": True,
        },
        {
            "prefer_hit": False,
            "avoid_violation": False,
            "prefer_scorable": False,
            "avoid_scorable": False,
            "prefer_content_scorable": True,
            "avoid_content_scorable": False,
            "prefer_content_hit": False,
            "prefer_content_all_terms_hit": False,
            "prefer_content_recall": 0.0,
        },
    ]
    rows = [
        _row("single-session-preference", "a", _arm_row(preference={"rule": rule}))
        for rule in rules
    ]
    block = summarize(rows, "a")["preference"]
    assert block["prefer_content_scorable_tasks"] == 2
    assert block["prefer_content_hit_rate_scorable_only"] == 0.5
    assert block["prefer_content_all_terms_hit_rate_scorable_only"] == 0.0
    assert block["mean_prefer_content_recall"] == 0.25
    assert block["avoid_content_scorable_tasks"] == 1
    assert block["avoid_content_hit_rate_scorable_only"] == 1.0
    assert block["rule_content_scorable_tasks"] == 2
    assert block["prefer_scorable_tasks"] == 0
    assert block["rule_binary_scorable_tasks"] == 2


def test_legacy_rule_without_scorable_flags_is_not_considered_scorable() -> None:
    """边界：旧结果缺 scorable 元数据时不能默认全部可判，避免 0/0 误导."""
    row = _row(
        "single-session-preference",
        "a",
        _arm_row(preference={"rule": {"prefer_hit": False, "avoid_violation": False}}),
    )
    block = summarize([row], "a")["preference"]
    assert block["prefer_scorable_tasks"] == 0
    assert block["prefer_hit_rate_scorable_only"] is None
    assert block["rule_binary_scorable_tasks"] == 0


def test_summarize_without_rows() -> None:
    """边界：空结果集如实返回 task_count 0，而不是除零."""
    assert summarize([], "a") == {"task_count": 0}


def test_summarize_omits_retrieval_metrics_when_recall_unknown() -> None:
    """边界：冻结证据重放没有召回标签时，不输出检索相关指标."""
    rows = [_row("t", "a", _arm_row(evidence_recall=None))]
    summary = summarize(rows, "a")
    assert "evidence_recall" not in summary
    assert "abstain_precision" not in summary
    assert "fabrication_rate_on_miss" not in summary
    assert summary["answer_accuracy"] == 1.0


def test_aggregate_splits_by_question_type() -> None:
    """正常路径：整体与分题型都要给出，且题型只包含出现过的."""
    rows = [
        _row("temporal-reasoning", "a", _arm_row()),
        _row("single-session-user", "a", _arm_row(substring=False, f1=0.0)),
    ]
    report = aggregate(rows, ("a",))
    assert report["overall"]["a"]["task_count"] == 2
    assert set(report["by_question_type"]) == {"temporal-reasoning", "single-session-user"}
    assert report["by_question_type"]["temporal-reasoning"]["a"]["answer_accuracy"] == 1.0
    assert report["by_question_type"]["single-session-user"]["a"]["answer_accuracy"] == 0.0
