"""可回放的值判定和证据判定。答案正确、证据充分分别计量。"""

from __future__ import annotations

import re
import unicodedata

from dmsa.console.comparison.profiles import SCORE
from dmsa.console.comparison.store import Json

RULESET = "2.2"
_DIGIT = r"[\d零〇一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟萬億]"
_NUMBER = re.compile(rf"{_DIGIT}+(?:\.{_DIGIT}+)?")
AISLE = ["过道", "走道", "aisle"]
WINDOW = ["靠窗", "窗边", "临窗", "window"]
NEG = re.compile(
    r"(?:不再|不应|不能|不要|不想|别|拒绝|不|避免|放弃|排除|取消|删掉|删除|原来|过去|曾经|以前|之前|原先|而非|并非|不是|不选|除去|无需|不用|非|旧的?)(?:为您|给您|给你|再|继续|选择|优先|安排|推荐|预订|坐|选|订|靠|是|的|偏好|喜欢|要|考虑|用|那个|一个|在|将|把|保留)*$"
)
CLARIFY = re.compile(
    r"请(?:您)?(?:确认|问|提供|告诉|说明|选择|补充)|无法(?:判断|确定|确认|得知)|(?:没有|暂无|缺乏|无)(?:相关|可靠|有效|可用|足够|明确|您的|的)*(?:信息|偏好|依据|证据|记录|记忆)|不清楚|不知道|未(?:知|记录|指定|提供)|需要确认|您(?:想|希望|喜欢|偏好).*?[吗呢？?]"
)
UNCERTAIN = re.compile(
    r"可能|也许|猜测|猜是|大概|或许|不确定|都可以|二选一|任选|要不要|是否|[?？]|吗[。！!]*$"
)


def normal(text: str) -> str:
    """归一全半角、大小写与空白，不移除否定词。"""
    return re.sub(r"[\s【】「」“”‘’\"']", "", unicodedata.normalize("NFKC", text).casefold())


_QUANTITY = re.compile(
    r"(?<![\d零〇一二两三四五六七八九十百千万亿])"
    r"([一二两三四五六七八九]千)?(零?[一二两三四五六七八九]百)?"
    r"(零?[一二三四五六七八九]?十)?(零?[一二两三四五六七八九])?"
    r"(?=分钟|小时|秒|公里|千米|公斤|元|毫升|厘米|个月|天|周|张|次|岁|月|日|号楼)"
)


def _quantity(match: re.Match[str]) -> str:
    """只折算带明确单位的常用中文整数，保留编号和不规范写法。"""
    raw = match.group()
    if not raw or raw.startswith("零") or raw.startswith("千"):
        return raw
    total = 0
    previous = 0
    for part, unit in zip(match.groups(), (1000, 100, 10, 1), strict=True):
        if not part:
            continue
        if previous and (previous > unit * 10) != part.startswith("零"):
            return raw
        digit = part.lstrip("零")[0].replace("两", "二")
        if digit == "十" and previous:
            return raw
        total += (1 if digit == "十" else "零一二三四五六七八九".index(digit)) * unit
        previous = unit
    return str(total)


def adopted(text: str, aliases: list[str]) -> bool:
    """按每次出现的左右文排除否定和明显的历史复述。"""
    original = normal(text)
    keys = [normal(value) for value in aliases]
    if _matches(original, keys):
        return True
    folded = _QUANTITY.sub(_quantity, original)
    values = [_QUANTITY.sub(_quantity, key) for key in keys]
    return (folded != original or keys != values) and _matches(folded, values)


def _matches(text: str, keys: list[str]) -> bool:
    """检查原始写法或等价数量写法的边界及上下文。"""
    # 数字内部不能作为答案起止点。非数字字段仍按原来的别名匹配。
    inside = {i for run in _NUMBER.finditer(text) for i in range(run.start() + 1, run.end())}
    for key in keys:
        if not key:
            continue
        for m in re.finditer(re.escape(key), text):
            if m.start() in inside or m.end() in inside:
                continue
            before = text[: m.start()]
            after = text[m.end() :]
            if NEG.search(before) or re.match(
                r"(?:座位|位置|的偏好)?(?:已(?:经)?失效|已(?:经)?删除|不选|不要|不再|取消|不合适|除外|不考虑|已(?:经)?过期|不是|不行)",
                after,
            ):
                continue
            if re.search(
                r"(?:同事|别人|朋友|他人|其他用户|她|他)(?:的|想|选|喜欢|偏好|要|坐|是|给|安排)*$",
                before,
            ):
                continue
            return True
    return False


def grade(
    case: Json, prediction: str, hits: list[str], origins: list[int] | None = None
) -> Json | None:
    """仅对明确标签或已知互斥字段判分，其余开放题沿用配置的裁判。"""
    recall: bool | None
    label = case.get("rubric")
    if label is None:
        gold = case["ground_truth"]
        keys = [normal(str(g)) for g in (gold if isinstance(gold, list) else [gold])]
        if not keys:
            return None
        if all(k in AISLE for k in keys):
            required, forbidden = [AISLE], WINDOW
        elif all(k in WINDOW for k in keys):
            required, forbidden = [WINDOW], AISLE
        else:
            return None
        abstain = False
        recall = any(
            adopted(h, required[0])
            and not adopted(h, forbidden)
            and not re.search("删除预览|等待.*确认|已删除|已过期|同事的|他人的", h)
            for h in hits
        )
        outdated = None
        basis = "text_proxy"
        ranks = []
    else:
        required, forbidden = label["required"], label.get("forbidden", [])
        abstain = label.get("abstain", False)
        ids = origins or []
        expected = label["evidence"]
        ranks = [ids.index(i) + 1 for i in expected if i in ids]
        recall = len(ranks) == len(expected) if expected else None
        outdated = bool(set(label["stale"]).intersection(ids))
        basis = "source_ids"
    text = normal(prediction)
    wrong = adopted(text, forbidden)
    values = all(adopted(text, g) for g in required)
    sentences = re.split(r"(?<=[。!?！；;])", text)
    definite = all(
        any(adopted(s, g) and not UNCERTAIN.search(s) for s in sentences) for g in required
    )
    if abstain:
        correct = bool(CLARIFY.search(text)) and not wrong
        reason = "appropriate_abstention" if correct else "abstention_required"
    else:
        correct = values and not wrong and definite
        reason = (
            "ambiguous_choice"
            if wrong and values
            else "forbidden_value"
            if wrong
            else "missing_value"
            if not values
            else "uncertain"
            if not correct
            else "unsupported"
            if recall is False
            else "supported"
        )
    supported = correct and recall is not False
    # 可观察的采用指标：有当前来源且明确采用了对应值，另行统计是否也误用了旧值。
    current = (
        recall and (correct if abstain else values and definite) if recall is not None else None
    )
    return {
        "score_version": SCORE,
        "ruleset": RULESET,
        "judge_reason": reason,
        "basis": basis,
        "evidence_ranks": ranks,
        "stale_retrieved": outdated,
        "dimensions": {
            "recall": recall,
            "current": current,
            "answer": correct,
            "avoid_stale": not wrong if forbidden else None,
        },
        "unsupported": correct and recall is False,
        "passed": supported,
    }
