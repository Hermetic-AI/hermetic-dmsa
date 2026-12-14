"""gate_sweep 的正常、异常与边界行为."""

from __future__ import annotations

import pytest

from benchmarks.vertical.gate_sweep import apply_threshold, sweep_rows


def _source(*, recall: bool = True, chars: int = 100) -> dict:
    """构造一条源回答结果."""
    return {
        "answer": "Delta",
        "answer_raw": "Delta",
        "abstained": False,
        "coverage": 0.8,
        "evidence_chars": chars,
        "evidence_recall": recall,
        "substring": True,
        "f1": 1.0,
        "seconds": 2.0,
        "prompt_tokens": 100,
        "eval_tokens": 10,
    }


def _row(coverage: float = 0.8) -> dict:
    """构造带 dated/gated 两臂的最小行."""
    gated = {**_source(), "coverage": coverage}
    return {
        "question_id": "q1",
        "question_type": "temporal-reasoning",
        "arms": {"sparse_evidence_dated": _source(), "sparse_evidence_gated": gated},
    }


def test_low_threshold_keeps_answer_and_scores() -> None:
    """正常路径：覆盖度高于阈值时沿用原回答与得分."""
    converted = apply_threshold(_source(), coverage=0.8, threshold=0.5)
    assert converted["abstained"] is False
    assert converted["answer"] == "Delta"
    assert converted["substring"] is True
    assert converted["seconds"] == 2.0


def test_high_threshold_abstains_and_counts_wrong() -> None:
    """正常路径：触发弃答时答案为 UNKNOWN、答错、模型成本归零."""
    converted = apply_threshold(_source(), coverage=0.4, threshold=0.5)
    assert converted["abstained"] is True
    assert converted["answer"] == "UNKNOWN"
    assert converted["substring"] is False
    assert converted["f1"] == 0.0
    assert converted["seconds"] == 0.0
    assert converted["prompt_tokens"] == 0


def test_abstained_preference_block_does_not_reuse_hidden_answer() -> None:
    """边界：门拦截后偏好规则/embedding 必须对应 UNKNOWN，而非原答案."""
    source = {
        **_source(),
        "preference": {
            "rule": {"prefer_hit": True, "avoid_violation": False},
            "embedding_similarity": 0.9,
            "judge": {"verdict": "ALIGNED"},
        },
    }
    converted = apply_threshold(source, coverage=0.1, threshold=0.5, gold="prefer Delta")
    assert converted["answer"] == "UNKNOWN"
    assert converted["preference"]["answer_field"] == "answer"
    assert converted["preference"]["rule"]["prefer_hit"] is False
    assert "embedding_similarity" not in converted["preference"]
    assert "judge" not in converted["preference"]


def test_empty_evidence_abstains_even_at_zero_threshold() -> None:
    """边界：没有证据时即使阈值为 0 也必须弃答."""
    converted = apply_threshold(_source(chars=0), coverage=1.0, threshold=0.0)
    assert converted["abstained"] is True


def test_sweep_rows_produces_one_arm_per_threshold() -> None:
    """正常路径：每题生成所有阈值臂，且保留原题元数据."""
    rows, arms = sweep_rows([_row(0.4)], (0.3, 0.5, 0.7))
    assert arms == ("gate@0.3", "gate@0.5", "gate@0.7")
    assert rows[0]["question_id"] == "q1"
    assert rows[0]["arms"]["gate@0.3"]["abstained"] is False
    assert rows[0]["arms"]["gate@0.5"]["abstained"] is True
    assert rows[0]["arms"]["gate@0.7"]["abstained"] is True


def test_oracle_gate_abstains_only_on_gold_miss() -> None:
    """边界：oracle 只按 gold 召回弃答，且明确不可部署."""
    hit = _row(0.9)
    hit["arms"]["sparse_evidence_dated"]["evidence_recall"] = True
    miss = _row(0.9)
    miss["arms"]["sparse_evidence_dated"]["evidence_recall"] = False
    rows, arms = sweep_rows([hit, miss], (0.5,), include_oracle=True)
    assert arms[-1] == "oracle_gold_miss_NOT_DEPLOYABLE"
    oracle = "oracle_gold_miss_NOT_DEPLOYABLE"
    assert rows[0]["arms"][oracle]["abstained"] is False
    assert rows[1]["arms"][oracle]["abstained"] is True


def test_sweep_rows_rejects_missing_recall_for_oracle() -> None:
    """异常路径：oracle 缺少 gold 召回标签时不能猜测."""
    row = _row(0.9)
    del row["arms"]["sparse_evidence_dated"]["evidence_recall"]
    with pytest.raises(ValueError, match="lacks evidence_recall"):
        sweep_rows([row], (0.5,), include_oracle=True)


def test_sweep_rows_rejects_missing_coverage() -> None:
    """异常路径：缺少覆盖度时明确报错，不能静默当成 0 或 1."""
    row = _row()
    row["arms"]["sparse_evidence_gated"]["coverage"] = None
    with pytest.raises(ValueError, match="has no stored coverage"):
        sweep_rows([row], (0.5,))
