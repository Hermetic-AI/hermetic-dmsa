"""最终汇总的指标口径，集中说明代理指标与不可部署上限."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.preference_lexical import RULE_CONTENT_VERSION
from benchmarks.vertical.scoring import RULE_ROUTING_VERSION, RULE_SCORE_VERSION


def metric_definitions() -> dict[str, Any]:
    """返回指标定义；避免把 substring 错误率称为人工事实性编造率."""
    return {
        "evidence_miss": "QA 实际 top-5 命中切片还原出的会话不含 answer_session_id",
        "evidence_hit_conditional_accuracy": (
            "hit 只表示至少一个 gold 会话进入 top-5，不保证所有 gold 会话或"
            "足够完整的答案片段都在证据中；hit/miss 条件准确率不是完美检索上限"
        ),
        "fabrication_rate_on_miss": (
            "兼容字段，等于 wrong_answer_rate_on_miss：证据未命中且 substring "
            "答错 / 全部证据未命中；是无依据作答的代理，不是人工事实性审计"
        ),
        "wrong_answer_rate_on_miss": "证据未命中仍作答且 substring 答错 / 全部未命中",
        "answer_rate_on_miss": "证据未命中仍作答 / 全部证据未命中，包含蒙对",
        "substantive_answer_on_miss": (
            "未命中且未被门拦截、非空白 raw、首行非 UNKNOWN 的回答数；"
            "比 answer_rate_on_miss 更严格地排除生成空值与显式 UNKNOWN，"
            "但仍不是人工事实性或编造审计"
        ),
        "safe_outcome": "答对，或证据未命中时弃答；safe_outcome_rate 不是官方准确率",
        "preference_rule_version": RULE_SCORE_VERSION,
        "preference_content_version": RULE_CONTENT_VERSION,
        "preference_routing_version": RULE_ROUTING_VERSION,
        "prompt_delivery": (
            "embed_system_in_prompt=true 将 system 前置到 user 文本；"
            "dmsa-eval-qwen3:4b 旧 chat-role run 的 system 被 prompt-only 模板丢弃，"
            "不能与 embedded run 混作同一提示条件"
        ),
        "preference_content_coverage": (
            "去掉固定模板元话语后的 gold 内容词命中比例；不识别否定、条件或极性，"
            "all terms hit 不是 ALIGNED，avoid mention 不是 VIOLATED，"
            "也不能用于跳过 judge"
        ),
        "sequence_ab_by_type": "分题型 McNemar 为探索性分析，未做多重比较校正",
        "oracle_gold_session": (
            "使用 answer_session_ids 的上下文上限，不可部署；不是片段级完美证据，"
            "且证据形态与 sparse chunk 不同，不能把全部差值归因于会话召回"
        ),
        "oracle_gold_chunk": (
            "top-50 sparse 候选经 answer_session_ids 过滤后保留至多 5 块，"
            "不可部署且受候选池与 packing 限制；gold_chits=0 不等于完整语料无答案，"
            "也不是完美片段级 oracle"
        ),
    }
