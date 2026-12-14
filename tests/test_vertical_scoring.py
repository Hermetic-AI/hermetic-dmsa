"""偏好题三级判分器的正常、异常与边界行为."""

from __future__ import annotations

import pytest

from benchmarks.vertical.scoring import (
    cosine,
    embedding_score,
    entity_terms,
    judge_score,
    preference_needs_judge,
    refresh_preference_embeddings,
    refresh_preference_rules,
    rule_score,
    split_gold,
)

GOLD = (
    "The user would prefer responses that suggest resources specifically tailored to "
    "Adobe Premiere Pro. They may not prefer general video editing resources or "
    "resources about Final Cut Pro."
)


def test_split_gold_separates_prefer_and_avoid() -> None:
    """正常路径：偏好句与雷区句必须分开."""
    prefer, avoid = split_gold(GOLD)
    assert "Adobe Premiere Pro" in prefer
    assert "Final Cut Pro" in avoid
    assert "Final Cut Pro" not in prefer


def test_split_gold_without_markers_returns_empty() -> None:
    """边界：没有任何偏好/雷区标记时两边都为空，而不是乱猜."""
    prefer, avoid = split_gold("The sky is blue.")
    assert prefer == ""
    assert avoid == ""


def test_entity_terms_keeps_entities_and_drops_function_words() -> None:
    """正常路径：大写实体短语保留，句首功能词丢弃."""
    entities = entity_terms("The user likes Adobe Premiere Pro and Sony lenses.")
    assert "adobe premiere pro" in entities
    assert "sony" in entities
    assert "the" not in entities


def test_entity_terms_exclude_sentence_initial_discourse_verbs() -> None:
    """边界：Considering 等句首动词不是偏好实体，不能贡献虚假命中."""
    gold = (
        "Considering their mixology class, the user would prefer cocktail "
        "suggestions with creative twists."
    )
    prefer, _ = split_gold(gold)
    assert entity_terms(prefer) == set()
    assert "consider" not in entity_terms(prefer)


def test_rule_score_detects_prefer_hit_and_avoid_violation() -> None:
    """正常路径：命中偏好实体记 prefer_hit，踩雷区实体记 avoid_violation."""
    good = rule_score("Here are advanced Adobe Premiere Pro tutorials.", GOLD)
    assert good["prefer_hit"] is True
    assert good["avoid_violation"] is False
    bad = rule_score("Try Final Cut Pro instead.", GOLD)
    assert bad["avoid_violation"] is True
    neutral = rule_score("I have no information.", GOLD)
    assert neutral["prefer_hit"] is False
    assert neutral["avoid_violation"] is False


def test_rule_score_entity_recall_distinguishes_partial_from_full_mention() -> None:
    """正常路径：任一命中与全部实体命中分开，避免地点词代表完整偏好."""
    gold = "The user would prefer hotels in Miami near Disneyland."
    partial = rule_score("Try a hotel in Miami.", gold)
    assert partial["prefer_hit"] is True
    assert partial["prefer_all_entities_hit"] is False
    assert partial["prefer_entity_recall"] == 0.5
    full = rule_score("Miami hotels near Disneyland are available.", gold)
    assert full["prefer_all_entities_hit"] is True
    assert full["prefer_entity_recall"] == 1.0


def test_rule_score_with_empty_gold_has_no_entities() -> None:
    """边界：gold 为空时实体数为 0，且不会误判命中."""
    result = rule_score("anything", "")
    assert result["prefer_entities"] == 0
    assert result["prefer_hit"] is False
    assert result["avoid_violation"] is False
    assert result["prefer_scorable"] is False
    assert result["avoid_scorable"] is False


def test_unscorable_gold_is_flagged_not_counted_as_miss() -> None:
    """边界：非大写短语目标抽不到实体时必须标记为不可判."""
    gold = (
        "The user would prefer responses with advanced settings tutorials. "
        "They might not prefer general editing resources."
    )
    result = rule_score("unknown", gold)
    assert result["prefer_entities"] == 0
    assert result["prefer_scorable"] is False
    # 雷区句同样没有大写实体，但不能因此当成"已避开雷区"。
    assert result["avoid_scorable"] is False


def test_cosine_handles_zero_and_empty_vectors() -> None:
    """边界：空向量或零向量返回 0，长度不一致也返回 0."""
    assert cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0
    assert cosine([], [1.0]) == 0.0
    assert cosine([1.0, 2.0], [1.0]) == 0.0


def test_embedding_score_uses_embedder_and_validates_count() -> None:
    """正常与异常路径：正常返回相似度，向量数量不对时报错."""

    class StubEmbedder:
        """返回固定向量的假嵌入器."""

        def embed_batch(self, texts):
            """按输入返回正交或相同向量."""
            if len(texts) != 2:
                raise ValueError("stub expects two texts")
            return [[1.0, 0.0], [1.0, 0.0]] if texts[0] == texts[1] else [[1.0, 0.0], [0.0, 1.0]]

    embedder = StubEmbedder()
    assert embedding_score(embedder, "same", "same") == 1.0
    assert embedding_score(embedder, "left", "right") == 0.0

    class BadEmbedder:
        """只返回一个向量的假嵌入器."""

        def embed_batch(self, texts):
            """忽略输入长度."""
            return [[1.0, 0.0]]

    with pytest.raises(ValueError, match="two vectors"):
        embedding_score(BadEmbedder(), "a", "b")


def test_judge_score_parses_verdict_and_flags_unverified() -> None:
    """正常与异常路径：能解析判定词，乱输出记 UNPARSED，且始终标记未标定."""

    def aligned(system: str, user: str) -> str:
        """返回 ALIGNED."""
        return "ALIGNED because it matches"

    def garbage(system: str, user: str) -> str:
        """返回无法解析的内容."""
        return "I am not sure"

    good = judge_score(aligned, "q", GOLD, "a")
    assert good["verdict"] == "ALIGNED"
    assert good["verified"] is False
    assert judge_score(garbage, "q", GOLD, "a")["verdict"] == "UNPARSED"


def test_refresh_preference_embeddings_is_idempotent() -> None:
    """正常/边界：完整输出重算相似度，保留旧值且不重复调用."""

    class StubEmbedder:
        """返回固定单位向量的假嵌入器."""

        def embed_batch(self, texts):
            """两条文本都返回相同向量."""
            return [[1.0, 0.0] for _ in texts]

    row = _preference_row()
    row["arms"]["a"]["preference"]["embedding_similarity"] = 0.4
    assert refresh_preference_embeddings([row], StubEmbedder()) == 1
    block = row["arms"]["a"]["preference"]
    assert block["embedding_similarity"] == 1.0
    assert block["embedding_similarity_first_line"] == 0.4
    assert refresh_preference_embeddings([row], StubEmbedder()) == 0


def test_preference_needs_judge_requires_explicit_confidence() -> None:
    """边界：普通实体命中和未校准 embedding 都不能跳过 judge."""
    assert preference_needs_judge({"prefer_hit": True}) is True
    assert preference_needs_judge({"avoid_violation": True}) is True
    confident = {"confident_verdict": "ALIGNED"}
    assert preference_needs_judge(confident) is False
    assert preference_needs_judge({}, {"calibrated": False, "verdict": "ALIGNED"}) is True
    calibrated = {"calibrated": True, "verdict": "UNRELATED"}
    assert preference_needs_judge({}, calibrated) is False


def test_parse_judge_verdict_handles_explanation_and_ambiguity() -> None:
    """边界：单个标签可从解释中恢复，多标签歧义必须 UNPARSED."""
    from benchmarks.vertical.scoring import parse_judge_verdict

    assert parse_judge_verdict("ALIGNED because matches") == "ALIGNED"
    assert parse_judge_verdict("The answer is not fully aligned. It is VIOLATED.") == ("UNPARSED")
    assert parse_judge_verdict("It is unrelated and mostly unrelated.") == "UNRELATED"
    assert parse_judge_verdict("Verdict: VIOLATED\nreason") == "VIOLATED"
    assert parse_judge_verdict("no label here") == "UNPARSED"


def _preference_row(*, abstained: bool = False, answer_field: str | None = None) -> dict:
    """构造一条带首行规则分与完整原始输出的偏好结果."""
    block = {"rule": {"prefer_hit": False}, "embedding_similarity": 0.4}
    if answer_field:
        block["answer_field"] = answer_field
    return {
        "question_type": "single-session-preference",
        "gold_answer": [GOLD],
        "arms": {
            "a": {
                "abstained": abstained,
                "answer_raw": ("Here are some resources:\n- Adobe Premiere Pro advanced settings"),
                "preference": block,
            }
        },
    }


def test_refresh_preference_rules_rescores_full_raw_once() -> None:
    """正常路径：用完整输出重算规则分，保留首行旧值且重复执行幂等."""
    row = _preference_row()
    assert refresh_preference_rules([row]) == 1
    block = row["arms"]["a"]["preference"]
    assert block["rule"]["prefer_hit"] is True
    assert block["rule_first_line"] == {"prefer_hit": False}
    assert block["answer_field"] == "answer_raw_rescored"
    assert block["embedding_similarity"] == 0.4
    assert refresh_preference_rules([row]) == 0


def test_refresh_preference_rules_handles_abstained_and_skips_new_runs() -> None:
    """边界：弃答旧块补齐 scorable 标记；新结果与重复执行不被覆盖."""
    abstained = _preference_row(abstained=True)
    abstained["arms"]["a"]["answer"] = "UNKNOWN"
    fresh = _preference_row(answer_field="answer_raw")
    assert refresh_preference_rules([abstained, fresh]) == 2
    block = abstained["arms"]["a"]["preference"]
    assert block["answer_field"] == "answer_rescored"
    assert block["rule"]["prefer_scorable"] is True
    assert block["rule"]["prefer_hit"] is False
    assert "rule_first_line" in block
    fresh_block = fresh["arms"]["a"]["preference"]
    assert "rule_first_line" not in fresh_block
    assert fresh_block["rule"]["rule_version"] == "entities-v3-content-v4.1"
    assert refresh_preference_rules([abstained, fresh]) == 0


def test_refresh_preference_rules_upgrades_v1_and_preserves_snapshot() -> None:
    """边界：已用完整答案的旧规则块只升级规则，不覆盖首行快照."""
    row = _preference_row(answer_field="answer_raw_rescored")
    old_rule = {"prefer_hit": True, "prefer_scorable": True}
    row["arms"]["a"]["preference"]["rule"] = old_rule
    row["arms"]["a"]["preference"]["rule_first_line"] = {"prefer_hit": False}
    assert refresh_preference_rules([row]) == 1
    block = row["arms"]["a"]["preference"]
    assert block["rule"]["rule_version"] == "entities-v3-content-v4.1"
    assert block["rule_entities_v1"] == old_rule
    assert block["rule_first_line"] == {"prefer_hit": False}
    assert refresh_preference_rules([row]) == 0


def test_refresh_preference_rules_preserves_v3_snapshot() -> None:
    """边界：v3 升级到 v4 时另存快照，不覆盖首行或 v1 历史."""
    row = _preference_row(answer_field="answer_raw_rescored")
    old_rule = {
        "rule_version": "entities-v3-recall-blocklist",
        "prefer_hit": True,
    }
    row["arms"]["a"]["preference"]["rule"] = old_rule
    assert refresh_preference_rules([row]) == 1
    block = row["arms"]["a"]["preference"]
    assert block["rule_snapshot_entities-v3-recall-blocklist"] == old_rule
    assert block["rule"]["rule_version"] == "entities-v3-content-v4.1"
    assert refresh_preference_rules([row]) == 0


def test_refresh_preference_rules_ignores_non_preference_rows() -> None:
    """异常路径：非偏好题即使结构相似也不处理."""
    row = _preference_row()
    row["question_type"] = "single-session-user"
    assert refresh_preference_rules([row]) == 0
