"""通用事实问答 judge（本地模型，未标定）.

与 ``benchmarks.vertical.scoring.judge_score`` 的区别：那个只判"偏好遵循度"，
本模块判"候选答案是否与参考答案等价"，用于没有官方 LLM judge 时的代理口径。

纪律：
- judge 只读问题、参考答案与候选答案，不得用于反向调检索参数；
- 未做双人一致率标定，结果必须带 ``verified: False``，不进任何官方口径；
- 弃答（UNKNOWN）不调用模型，直接记为 ``ABSTAINED``。

解析兼容：本地小模型常输出中文「正确/错误」，或在一个回答里续写多个示例。
先看首行是否直接给出判定；否则取**第一个**显式 ``Verdict:`` / ``判定:`` 标记。
两者都无法识别时返回 UNPARSED，不扫描后续文本，避免把续写示例当成该题结论。
"""

from __future__ import annotations

import re
from collections.abc import Callable

JUDGE_SYSTEM = (
    "You grade a candidate answer against reference answers. "
    "Reply with exactly one word: CORRECT if the candidate conveys the same "
    "information as any reference answer, otherwise INCORRECT. "
    "Chinese replies are allowed: 正确 or 错误. "
    "Ignore differences in wording, language, formatting and extra harmless detail. "
    "A candidate that refuses, says UNKNOWN, or contradicts the reference is INCORRECT."
)
PromptCall = Callable[[str, str], str]
ABSTAIN_MARKERS = (
    "UNKNOWN",
    "I DON'T KNOW",
    "CANNOT ANSWER",
    "未知",
    "无法回答",
    "无法确定",
    "不知道",
)
_VERDICT_MARKER = re.compile(
    r"(?:verdict|判定|结论)\s*[:：]\s*([^\n]{0,24})", re.IGNORECASE
)
_INCORRECT_TOKENS = ("incorrect", "not correct", "错误", "不正确", "不对")
_CORRECT_TOKENS = ("correct", "正确", "对的")


def build_judge_prompt(question: str, golds: list[str], answer: str) -> str:
    """组装 judge 的用户提示."""
    references = "\n".join(f"- {gold}" for gold in golds) or "- (none)"
    return (
        f"Question:\n{question}\n\n"
        f"Reference answers:\n{references}\n\n"
        f"Candidate answer:\n{answer}\n\n"
        "Verdict:"
    )


def is_abstention(answer: str) -> bool:
    """判断候选答案是否属于弃答（短拒绝或首行以拒绝词开头）."""
    text = str(answer).strip()
    if not text:
        return True
    upper = text.upper()
    first_line = upper.splitlines()[0].strip(" *`。.")
    if first_line.startswith(ABSTAIN_MARKERS):
        return True
    return len(text) <= 60 and any(marker in upper for marker in ABSTAIN_MARKERS)


def _classify(fragment: str) -> str | None:
    """把一小段文本归类为 CORRECT / INCORRECT；无法识别返回 None."""
    lowered = fragment.lower()
    if any(token in lowered for token in _INCORRECT_TOKENS):
        return "INCORRECT"
    if any(token in lowered for token in _CORRECT_TOKENS):
        return "CORRECT"
    return None


def parse_verdict(raw: object) -> str:
    """从 judge 原始输出解析判定词；无法识别返回 UNPARSED.

    首行能识别时直接采用；否则使用第一个显式判定标记；都无法识别时返回
    UNPARSED，不扫描后续文本（后续内容可能是模型续写的无关示例）。
    """
    text = str(raw or "")
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    first_line_verdict = _classify(first_line[:40])
    if first_line_verdict:
        return first_line_verdict
    marker = _VERDICT_MARKER.search(text)
    if marker:
        return _classify(marker.group(1)) or "UNPARSED"
    return "UNPARSED"


def judge_answer(
    prompt_call: PromptCall,
    question: str,
    golds: list[str],
    answer: str,
) -> dict[str, object]:
    """返回 ``{"verdict", "raw", "verified"}``."""
    if is_abstention(answer):
        return {"verdict": "ABSTAINED", "raw": "", "verified": False}
    raw = prompt_call(JUDGE_SYSTEM, build_judge_prompt(question, golds, answer))
    return {
        "verdict": parse_verdict(raw),
        "raw": str(raw)[:200],
        "verified": False,
    }
