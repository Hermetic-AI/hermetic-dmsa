"""03 完整证据组合的共享测试样本.

样本按设计文档的 A/B/C/D/E 构造: 三条复述一般规则, 一条说明北京采用乙表, 一条
给出乙表金额。样本只提供正文与来源, 不提供"正确组合", 组合必须由算法自己找出来。
"""

from __future__ import annotations

from dmsa.memory.kernel.evidence_adapter import candidates_from_messages
from dmsa.memory.kernel.evidence_models import EvidenceCandidate, FacetSpec

# 查询"北京按哪张表、金额多少"需要回答的两个子问题, 外加一条不必需的通则。
SPECS: tuple[FacetSpec, ...] = (
    FacetSpec("scope", keywords=("北京",), label="适用关系"),
    FacetSpec("amount", keywords=("650",), label="金额"),
    FacetSpec("general", keywords=("500",), label="一般规则", required=False),
)

# 三条复述一般规则, 一条特殊条款, 一条金额。
MESSAGES: tuple[dict[str, object], ...] = (
    {
        "id": "A",
        "text": "国内出差住宿费按一般规定执行，上限 500 元。",
        "source": "msg-a",
        "score": 0.95,
    },
    {
        "id": "B",
        "text": "国内出差的住宿费上限是 500 元，按一般规定执行。",
        "source": "msg-b",
        "score": 0.93,
    },
    {
        "id": "C",
        "text": "住宿费标准：国内出差上限 500 元，执行一般规定。",
        "source": "msg-c",
        "score": 0.91,
    },
    {
        "id": "D",
        "text": "北京地区出差按乙表执行。",
        "source": "msg-d",
        "score": 0.60,
    },
    {
        "id": "E",
        "text": "乙表：国内出差住宿费上限 650 元。",
        "source": "msg-e",
        "score": 0.55,
        "aliases": ("乙表",),
    },
)

# 单条即可写全地点与金额的原文。
FULL_MESSAGE: dict[str, object] = {
    "id": "F",
    "text": "北京地区出差按乙表执行，住宿费上限 650 元。",
    "source": "msg-f",
    "score": 0.70,
}

# 带否定条件的金额条款: 裁剪掉这句会反转含义。
GUARDED_MESSAGE: dict[str, object] = {
    "id": "G",
    "text": "乙表：国内出差住宿费上限 650 元；一线城市不适用乙表。",
    "source": "msg-g",
    "score": 0.58,
    "aliases": ("乙表",),
}


def build(messages: tuple[dict[str, object], ...] = MESSAGES) -> tuple[EvidenceCandidate, ...]:
    """按共享样本构造候选."""
    return candidates_from_messages(messages, SPECS)


def sample() -> tuple[EvidenceCandidate, ...]:
    """返回 A 到 E 的候选."""
    return build()


def with_guard() -> tuple[EvidenceCandidate, ...]:
    """返回把 E 换成带否定条件版本的候选."""
    return build((*MESSAGES[:-1], GUARDED_MESSAGE))
