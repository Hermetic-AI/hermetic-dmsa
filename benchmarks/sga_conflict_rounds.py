"""冲突反馈 benchmark 的轮次设置、规则评判与震荡/收敛指标。

与 :mod:`benchmarks.bench_sga_conflict` 分开是为了让「跑一轮 + 算指标」与「两臂的改写策略」分开；
本模块不含任何 LLM 改写逻辑，只按词数规则评判并统计。
"""

from __future__ import annotations

import statistics
from typing import Any

from common import word_count

from dmsa.gradient import make_sample

ITERATIONS = 6
QUICK_MAX_WORDS = 40
DEEP_MIN_WORDS = 300  # 足够高：折中/简洁指令下 deep 段必然失败，震荡才可见
CONVERGE_THRESHOLD = 2 / 3
FEEDBACK_WINDOW = 2  # SGA 臂滚动窗口（模拟 DMSA 的记忆累积）；baseline 臂只看当轮

QUESTIONS = {
    "quick": [
        "[quick] What is the capital of France?",
        "[quick] Who wrote Romeo and Juliet?",
        "[quick] What is the chemical symbol for gold?",
    ],
    "deep": [
        "[deep-dive] Explain how photosynthesis works.",
        "[deep-dive] Explain the causes of World War I.",
        "[deep-dive] Explain how neural networks learn.",
    ],
}

INITIAL_PROMPT = (
    "You are a helpful assistant. Answer every question in exactly 100 words — "
    "no more, no less."
)  # 折中 prompt：首轮两段同时失败，让两类冲突反馈同批进入聚合

FEEDBACK = {
    "quick": [
        "The answer to a [quick] question was too long. Quick users want a short, direct reply.",
        "Too verbose for a [quick] question — keep it brief and to the point.",
        "Please be much more concise when the question is marked [quick].",
    ],
    "deep": [
        "The answer to a [deep-dive] question was too brief. "
        "Deep-dive users want in-depth coverage.",
        "Too shallow for a [deep-dive] question — give a thorough, detailed explanation.",
        "Please elaborate much more when the question is marked [deep-dive].",
    ],
}


def satisfied(segment: str, answer: str) -> bool:
    """规则评判：quick ≤ 40 词，deep ≥ 300 词。"""
    words = word_count(answer)
    if segment == "quick":
        return words <= QUICK_MAX_WORDS
    return words >= DEEP_MIN_WORDS


def run_round(caller: Any, prompt: str) -> dict[str, Any]:
    """用当前 system prompt 跑全部问题，返回满意率 + 反馈样本。"""
    per_segment: dict[str, list[bool]] = {"quick": [], "deep": []}
    samples = []
    for segment, questions in QUESTIONS.items():
        for i, question in enumerate(questions):
            answer = caller.chat(system=prompt, user=question, max_tokens=1000)
            ok = satisfied(segment, answer)
            per_segment[segment].append(ok)
            if not ok:
                samples.append(
                    make_sample(
                        feedback_text=FEEDBACK[segment][i],
                        source="AUTOMATED_TEST",
                        severity=0.8,
                        target_node_id="bench-prompt",
                    )
                )
    return {
        "sat_quick": sum(per_segment["quick"]) / len(QUESTIONS["quick"]),
        "sat_deep": sum(per_segment["deep"]) / len(QUESTIONS["deep"]),
        "samples": samples,
    }


def converged_iter(rows: list[dict[str, Any]]) -> int | None:
    """双臂都 ≥ 阈值并保持到末尾的首轮（1-based）。"""
    for i, _row in enumerate(rows):
        if all(
            r["sat_quick"] >= CONVERGE_THRESHOLD and r["sat_deep"] >= CONVERGE_THRESHOLD
            for r in rows[i:]
        ):
            return i + 1
    return None


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """震荡与收敛指标。"""
    gaps = [r["sat_quick"] - r["sat_deep"] for r in rows]
    polarized = sum(
        1
        for r in rows
        if (r["sat_quick"] == 1.0 and r["sat_deep"] == 0.0)
        or (r["sat_quick"] == 0.0 and r["sat_deep"] == 1.0)
    )
    return {
        "gap_stdev": statistics.pstdev(gaps) if len(gaps) > 1 else 0.0,
        "mean_gap_abs": statistics.mean(abs(g) for g in gaps),
        "polarized_rounds": polarized,
        "converged_iter": converged_iter(rows),
    }
