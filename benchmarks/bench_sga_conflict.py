"""Benchmark 1：冲突反馈下的 prompt 优化 —— SGA vs TextGrad 式拼接基线。

验证 `analysis/02_semantic_gradient_aggregation.md` 的声称：
文本梯度冲突（"简洁 vs 详尽"）时，拼接+LLM 总结会震荡，SGA 的
聚类 + 冲突检测 + 条件分支应更稳、更快收敛。

设置：
- 两类用户段，偏好直接冲突：[quick] 问题要 ≤40 词，[deep-dive] 问题要 ≥300 词
- 评判 = 规则（word count），零 LLM judge 噪声
- baseline 臂：当轮反馈拼接 → LLM 归并为**单条无条件指令**（TextGrad 的
  ephemeral batch 梯度 + ``_check_and_reduce_gradients`` 语义，无记忆）
- SGA 臂：滚动窗口累积反馈 → SGAAggregator（OpenAI 嵌入 + LLMFusion）
  → 冲突分支 → LLM 改写（DMSA 的记忆持久化 + 聚合语义）

两臂反馈可见性不同是有意的：被测的正是"无记忆的批量梯度归约" vs
"有记忆的梯度聚合"这个设计差异本身。

指标：每轮各段满意率、满意率之差的 stdev（震荡）、极化轮数、
双臂都 ≥2/3 满意的首轮（收敛速度）、LLM 调用数。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # common.py
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from common import (
    CHAT_MODEL,
    EMBEDDING_DIM,
    EMBEDDING_MODEL,
    LLMCaller,
    dump_results,
)
from sga_conflict_rounds import (
    DEEP_MIN_WORDS,
    FEEDBACK_WINDOW,
    INITIAL_PROMPT,
    ITERATIONS,
    QUICK_MAX_WORDS,
    run_round,
    summarize,
)

from dmsa.gradient import (
    LLMFusion,
    OpenAIEmbedder,
    SGAAggregator,
    StaticFusion,
)


def _baseline_rewrite(caller: LLMCaller, prompt: str, samples: list[Any]) -> str:
    """TextGrad 风格基线：把窗口内全部反馈归并成**一条**全局指令。

    忠实复现 TextGrad ``_check_and_reduce_gradients`` 的语义：拼接 +
    LLM 归约为单一指令（禁止条件分支）。失败模式 = 折中（双臂都不满意）
    或在两个极端间震荡。SGA 臂的卖点恰恰是条件分支能存活。
    """
    numbered = "\n".join(f"{i}. {s.feedback_text}" for i, s in enumerate(samples, 1))
    directive = caller.chat(
        system=(
            "You consolidate user feedback into rules for an assistant. "
            "Output ONLY the consolidated rule."
        ),
        user=(
            "Consolidate ALL the feedback below into ONE single global rule "
            "(at most 2 sentences) that applies to EVERY answer. The rule must "
            "be unconditional — no if/else, no per-case handling.\n\n"
            f"{numbered}"
        ),
    )
    return f"{INITIAL_PROMPT}\n{directive}"


def _sga_rewrite(
    caller: LLMCaller,
    aggregator: SGAAggregator,
    prompt: str,
    samples: list[Any],
) -> tuple[str, dict[str, Any]]:
    """SGA：聚类 + 融合 + 冲突分支 → LLM 改写 prompt。"""
    result = aggregator.aggregate(samples, feedback_id="bench")
    blocks = []
    for fused in result.fused_gradients:
        block = f"- cluster {fused.cluster_id}: {fused.fused_text}"
        if fused.branch_conditions:
            block += "\n  branches: " + " | ".join(fused.branch_conditions)
        blocks.append(block)
    new_prompt = caller.chat(
        system="You are an expert prompt engineer. Output ONLY the rewritten system prompt.",
        user=(
            "Current system prompt:\n"
            f'"""{prompt}"""\n\n'
            "Aggregated feedback gradients (conflicting clusters include "
            "conditional branches):\n"
            + "\n".join(blocks)
            + "\n\nRewrite the system prompt to address every gradient. "
            "If a gradient has conditions (if/else branches), KEEP that "
            "conditional structure in the rewritten prompt. "
            "Output ONLY the new system prompt."
        ),
    )
    info = {
        "cluster_count": len(result.clusters),
        "conflicts": sum(1 for f in result.fused_gradients if f.has_conflict),
        "branches": [list(f.branch_conditions) for f in result.fused_gradients],
    }
    return new_prompt, info


def main() -> None:
    """跑双臂 benchmark 并落盘结果。

    两臂的反馈可见性不同，这是有意的、也正是被测的设计差异：
    - baseline 臂只看**当轮**反馈（TextGrad 的 ephemeral batch 梯度语义）
    - SGA 臂看**滚动窗口**的累积反馈（DMSA 的记忆持久化 + 聚合语义）
    """
    caller = LLMCaller()

    # ---- baseline 臂（TextGrad 式：当轮反馈拼接归并，无记忆） ----
    prompt = INITIAL_PROMPT
    baseline_rows: list[dict[str, Any]] = []
    for iteration in range(1, ITERATIONS + 1):
        round_result = run_round(caller, prompt)
        samples = round_result.pop("samples")
        baseline_rows.append({"iter": iteration, "prompt": prompt, **round_result})
        print(
            f"[baseline] iter {iteration}: quick={round_result['sat_quick']:.0%} "
            f"deep={round_result['sat_deep']:.0%} feedbacks={len(samples)}",
            flush=True,
        )
        if samples:
            prompt = _baseline_rewrite(caller, prompt, samples)
    baseline_calls = caller.chat_calls

    # ---- SGA 臂 ----
    aggregator = SGAAggregator(
        embedder=OpenAIEmbedder(
            client=caller.client, model=EMBEDDING_MODEL, dim=EMBEDDING_DIM
        ),
        fusion=LLMFusion(
            client=caller.client, model=CHAT_MODEL, fallback=StaticFusion()
        ),
    )
    prompt = INITIAL_PROMPT
    history = []
    sga_rows: list[dict[str, Any]] = []
    sga_infos: list[dict[str, Any]] = []
    stable_rounds = 0
    for iteration in range(1, ITERATIONS + 1):
        round_result = run_round(caller, prompt)
        samples = round_result.pop("samples")
        history.append(samples)
        sga_rows.append({"iter": iteration, "prompt": prompt, **round_result})
        print(
            f"[sga] iter {iteration}: quick={round_result['sat_quick']:.0%} "
            f"deep={round_result['sat_deep']:.0%} feedbacks={len(samples)}",
            flush=True,
        )
        # 连续 2 轮零失败 = 已稳定收敛（temperature=0 确定性），提前结束省时
        if not samples:
            stable_rounds += 1
            if stable_rounds >= 2:
                print(f"[sga] stable for 2 rounds, early stop at iter {iteration}", flush=True)
                break
        else:
            stable_rounds = 0
        window = [s for batch in history[-FEEDBACK_WINDOW:] for s in batch]
        if window:
            prompt, info = _sga_rewrite(caller, aggregator, prompt, window)
            print(
                f"[sga] iter {iteration} aggregate: clusters={info['cluster_count']} "
                f"conflicts={info['conflicts']} branches={info['branches']}",
                flush=True,
            )
            sga_infos.append({"iter": iteration, **info})
    sga_calls = caller.chat_calls - baseline_calls

    summary = {
        "baseline": {**summarize(baseline_rows), "chat_calls": baseline_calls},
        "sga": {**summarize(sga_rows), "chat_calls": sga_calls},
    }
    path = dump_results(
        "sga_conflict",
        {
            "config": {
                "iterations": ITERATIONS,
                "quick_max_words": QUICK_MAX_WORDS,
                "deep_min_words": DEEP_MIN_WORDS,
                "chat_model": CHAT_MODEL,
                "embedding_model": EMBEDDING_MODEL,
            },
            "baseline_rows": baseline_rows,
            "sga_rows": sga_rows,
            "sga_aggregation": sga_infos,
            "summary": summary,
        },
    )

    # ---- 打印摘要 ----
    print("\n=== SGA vs TextGrad-style concat baseline ===")
    print(f"{'iter':>4} | {'base quick':>10} {'base deep':>9} | {'sga quick':>9} {'sga deep':>8}")
    for b, s in zip(baseline_rows, sga_rows, strict=False):
        print(
            f"{b['iter']:>4} | {b['sat_quick']:>10.0%} {b['sat_deep']:>9.0%} | "
            f"{s['sat_quick']:>9.0%} {s['sat_deep']:>8.0%}"
        )
    print("\nsummary:")
    for arm, s in summary.items():
        print(
            f"  {arm:>8}: gap_stdev={s['gap_stdev']:.3f} "
            f"polarized={s['polarized_rounds']}/{ITERATIONS} "
            f"converged_iter={s['converged_iter']} calls={s['chat_calls']}"
        )
    print(f"\nresults -> {path}")


if __name__ == "__main__":
    main()
