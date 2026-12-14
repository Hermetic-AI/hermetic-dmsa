"""弃答门离线评估的正常、异常与边界行为."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.vertical.gate_eval import (
    evaluate,
    evidence_recall,
    evidence_text,
    load_dump,
    median_top1,
    top1_scores,
    variants,
)


def _row(question: str, hits: list[dict[str, object]], ranked: list[str], gold: list[str]) -> dict:
    """构造一条命中转储行."""
    return {
        "question": question,
        "hits": hits,
        "ranked": ranked,
        "gold_session_ids": gold,
    }


def test_evidence_recall_detects_gold_session() -> None:
    """正常路径：gold 会话进入 top-k 记为命中."""
    assert evidence_recall(["a", "b"], ["b"]) is True
    assert evidence_recall(["a", "b"], ["c"]) is False
    assert evidence_recall([], ["a"]) is False


def test_evidence_text_numbers_blocks() -> None:
    """正常路径：证据块按 [evidence N] 编号拼接."""
    text = evidence_text([{"content": "alpha"}, {"content": "beta"}])
    assert text.startswith("[evidence 1]\nalpha")
    assert "[evidence 2]\nbeta" in text
    assert evidence_text([]) == ""


def test_evaluate_perfect_gate() -> None:
    """正常路径：门与标签完全一致时精确率、召回率和未命中作答率正确."""
    decisions = [(True, True), (False, False), (True, True)]
    result = evaluate(decisions)
    assert result["cases"] == 3
    assert result["abstain_rate"] == 0.6667
    assert result["abstain_precision"] == 1.0
    assert result["abstain_recall"] == 1.0
    assert result["answer_rate_on_miss"] == 0.0
    assert result["fabrication_rate_on_miss"] is None


def test_evaluate_reports_answer_on_miss_and_missed_abstain() -> None:
    """正常路径：该弃答却作答计入未命中作答率，漏弃答拉低召回."""
    decisions = [(False, True), (True, False), (False, False)]
    result = evaluate(decisions)
    assert result["abstain_precision"] == 0.0
    assert result["abstain_recall"] == 0.0
    assert result["answer_rate_on_miss"] == 1.0
    assert result["fabrication_rate_on_miss"] is None


def test_evaluate_without_should_abstain_cases() -> None:
    """边界：没有任何应当弃答的样本时召回率为 None，而不是 0."""
    result = evaluate([(False, False), (True, False)])
    assert result["should_abstain_cases"] == 0
    assert result["abstain_recall"] is None
    assert result["answer_rate_on_miss"] is None
    assert result["fabrication_rate_on_miss"] is None


def test_variants_reports_all_four_gates() -> None:
    """正常路径：四个门变体都要给出指标."""
    rows = [
        _row(
            "Which airline do I prefer?",
            [{"content": "user prefers Delta airline"}],
            ["s1"],
            ["s1"],
        ),
        _row("Which airline do I prefer?", [], [], ["s2"]),
    ]
    result = variants(rows)
    assert set(result) == {
        "coverage<0.5",
        "hits<4",
        "score_floor_survivors<4",
        "oracle_gold_miss_NOT_DEPLOYABLE",
        "coverage_or_hits",
        "coverage_and_hits",
    }
    assert result["coverage<0.5"]["cases"] == 2
    assert result["hits<4"]["abstain_rate"] == 1.0


def test_score_floor_survivors_gate_uses_relative_tail_cutoff() -> None:
    """边界：前 min_evidence 条保底，第 5 条起低于 0.45*best 才被截断."""
    rows = [
        _row(
            "q",
            [
                {"score": 1.0},
                {"score": 1.0},
                {"score": 1.0},
                {"score": 1.0},
                {"score": 0.1},
            ],
            ["s1"],
            ["s1"],
        )
    ]
    result = variants(rows)["score_floor_survivors<4"]
    assert result["abstain_rate"] == 0.0
    short_rows = [_row("q", [{"score": 0.1}], [], ["s2"])]
    result = variants(short_rows)["score_floor_survivors<4"]
    assert result["abstain_rate"] == 1.0


def test_oracle_gold_miss_gate_is_perfect_but_flagged() -> None:
    """边界：oracle 上限必须完美，同时名字明确不可部署."""
    rows = [
        _row("q", [{"content": "x"}], ["s1"], ["s1"]),
        _row("q", [], [], ["s2"]),
    ]
    result = variants(rows)["oracle_gold_miss_NOT_DEPLOYABLE"]
    assert result["abstain_precision"] == 1.0
    assert result["abstain_recall"] == 1.0
    assert result["answer_rate_on_miss"] == 0.0


def test_load_dump_skips_blank_lines(tmp_path: Path) -> None:
    """边界：空行必须被跳过."""
    path = tmp_path / "hits.jsonl"
    path.write_text(json.dumps(_row("q", [], [], [])) + "\n\n", encoding="utf-8")
    assert len(load_dump(path)) == 1


def test_top1_scores_and_median() -> None:
    """正常路径：无命中记 0，中位数按全量计算."""
    rows = [
        {"hits": [{"score": 0.4}]},
        {"hits": [{"score": 0.2}]},
        {"hits": []},
    ]
    assert top1_scores(rows) == [0.4, 0.2, 0.0]
    assert median_top1(rows) == 0.2


def test_median_top1_with_empty_rows() -> None:
    """边界：空输入返回 0，不抛异常."""
    assert top1_scores([]) == []
    assert median_top1([]) == 0.0


def test_variants_includes_score_variant_when_threshold_given() -> None:
    """正常路径：给阈值时必须多出一个 top1_score 变体."""
    rows = [
        _row(
            "Which airline do I prefer?",
            [{"content": "user prefers Delta airline", "score": 0.5}],
            ["s1"],
            ["s1"],
        ),
        _row(
            "Which airline do I prefer?",
            [{"content": "unrelated text", "score": 0.01}],
            [],
            ["s2"],
        ),
    ]
    result = variants(rows, score_threshold=0.1)
    assert "top1_score<0.100000" in result
    assert result["top1_score<0.100000"]["abstain_rate"] == 0.5


def test_variants_coverage_sweep_adds_thresholds() -> None:
    """正常路径：敏感性扫描要为每个阈值给出指标，且更严阈值弃答更多."""
    rows = [
        _row(
            "Which airline do I prefer?",
            [{"content": "user prefers Delta airline", "score": 0.5}],
            ["s1"],
            ["s1"],
        ),
        _row(
            "Which airline do I prefer?",
            [{"content": "totally unrelated text", "score": 0.01}],
            [],
            ["s2"],
        ),
    ]
    result = variants(rows, coverage_sweep=[0.9])
    assert "coverage<0.5" in result
    assert "coverage<0.9" in result
    assert result["coverage<0.9"]["abstain_rate"] >= result["coverage<0.5"]["abstain_rate"]


def test_variants_without_sweep_keeps_default_only() -> None:
    """边界：不传扫描时只保留默认覆盖度阈值."""
    rows = [_row("Which airline do I prefer?", [], [], ["s2"])]
    result = variants(rows)
    assert "coverage<0.5" in result
    assert "coverage<0.9" not in result
