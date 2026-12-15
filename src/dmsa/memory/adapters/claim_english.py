"""英文断言提取的词表与子句级模式: 与中文词表同一组函数、同一口径.

对应开发手册 01 方向「拆出事实和限制」的英文面: 只认句中写明的范围词与更新词, 不读库、
不做语义推断。范围取值 (地区名、月份) 全部来自输入文本, 这里没有任何地名清单。函数与
返回形状同 :mod:`dmsa.memory.adapters.claim_patterns`, 句级解析
(:mod:`claim_english_sentences`) 按同一条「子句间继承主语、关系、范围与有效期」的流程
套用。金额写成「数字元」(人民币) 或「数字美元 / 欧元」; 月份写成两位数字; 地区名与城市
统一小写 (查询与断言两侧同一函数, 大小写不同不算两个范围); 代词主语 (I / we) 与中文的
「我」一样保留, 写入侧靠它认出同一个人的更正。日期与时刻见 :mod:`claim_english_dates`。

首版支持面: 工作日 / 周末偏好、显式金额修订、带起止日期的临时例外; 识别逗号与 but /
except 分句、否定 (no more / no longer)、also like、might / may、only / limited to 与
unchanged / everything else stays the same。
"""

from __future__ import annotations

import re

from dmsa.memory.adapters.claim_english_dates import (
    MAY_RE,
    MONTH_DAY,
    MONTH_RE,
    clock,
    extract_date_window,
    month_of,
)
from dmsa.memory.kernel.scope_guards import Guard, normalize_guard

# ---- 更正语气词表 -------------------------------------------------
REPLACE_RE = re.compile(
    r"\b(?:changed?\s+to|switched?\s+to|revised\s+to|updated?\s+to|raised?\s+to|lowered?\s+to|"
    r"instead(?:\s+of)?|is\s+now|are\s+now|no\s+longer|no\s+more(?! than)|"
    r"anymore|any\s+more|now)\b",
    re.I,
)
NARROW_RE = re.compile(
    r"\b(?:only|just|limited\s+to|restricted\s+to|except(?:\s+for)?|during)\b", re.I
)
PRESERVE_RE = re.compile(
    r"\b(?:unchanged|stays?\s+the\s+same|remains?|as\s+before|everything\s+else|otherwise|"
    r"same\s+as\s+before)\b",
    re.I,
)
# 区分大小写: 大写的 May 是月份, 不是情态动词 (介词后的小写 may 另由 MAY_RE 摘掉)。
UNCERTAIN_RE = re.compile(
    r"\b(?:[Mm]aybe|[Mm]ight|may|[Pp]erhaps|[Pp]robably|[Pp]ossibly|[Tt]hinking\s+of|"
    r"[Cc]onsidering|[Pp]lanning\s+to|[Nn]ot\s+sure|[Ii]\s+guess|[Hh]eard|[Tt][Bb][Cc]|"
    r"[Tt]o\s+be\s+decided)\b"
)
RETRACT_RE = re.compile(
    r"\b(?:cancelled|canceled|withdrawn|retracted|void|rescinded|repealed|invalidated|"
    r"no\s+longer\s+valid|not\s+valid\s+anymore)\b",
    re.I,
)
ALSO_RE = re.compile(
    r"\b(?:also|additionally)\s+(?:like|likes|love|prefer|drink|use|want|enjoy)\b", re.I
)
QUESTION_RE = re.compile(r"\?\s*$")

# ---- 范围 (guard) 模式 -------------------------------------------
DAY_CLASS_RE = re.compile(
    r"\b(?:weekdays?|(?:mon|tues|wednes|thurs|fri)days?|working\s+days?)\b", re.I
)
WEEKEND_RE = re.compile(r"\b(?:weekends?|(?:satur|sun)days?)\b", re.I)
EXAM_WEEK_RE = re.compile(r"\bexam\s+weeks?\b", re.I)
DAYS = (
    r"weekdays?|weekends?|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|working\s+days?|"
    r"exam\s+weeks?"
)
# 「Domestic travel …」「Beijing area …」: travel / area 之前那个词是输入给定的范围名, 不做
# 地名推断; 冠词、代词、疑问词与 business / work 这类泛指定语不算。
_STOP = (
    "what|which|when|where|how|who|the|a|an|my|our|your|i|we|you|it|they|this|that|these|those|"
    "on|in|for|from|since|during|at|by|to|of|is|are|was|were|business|work|annual|daily|every|"
    "each|no|any|some|next|last|upcoming|future|previous|all"
)
REGION_RE = re.compile(
    rf"(?<![\w-])(?!(?:{_STOP})\b)([A-Za-z]+)\s+(?:travel|trip|area|region)\b", re.I
)
CITY_LIMIT_RE = re.compile(
    r"(?:\bonly\s+(?:in|for|to|during|on)|\blimited\s+to|\brestricted\s+to|\bexcept\s+(?:in|for))"
    r"\s+(?:the\s+)?([A-Za-z]+)",
    re.I,
)

# ---- 关系与值模式 -------------------------------------------------
RELATION_BELONGS_RE = re.compile(r"\b(?:belongs?\s+to|part\s+of|falls?\s+under)\b", re.I)
RELATION_LIMIT_RE = re.compile(r"\b(?:limits?|caps?|budget|allowance|quota|reimbursement)\b", re.I)
RELATION_CLOSING_RE = re.compile(r"\b(?:closes?|closed|open?s?\s+until|closing\s+time)\b", re.I)
# 不收 use / uses: 技术说明里太常见 (「Windows uses SQLite cache」), 不是谁的偏好。
RELATION_PREFERENCE_RE = re.compile(
    r"\b(?:prefer|likes?|love|enjoy|favourites?|favorites?|drinks?|drinking)\b", re.I
)
RELATION_HOME_RE = re.compile(r"\b(?:lives?\s+in|living\s+in|moved?\s+to|relocat\w+\s+to)\b", re.I)
YUAN_RE = re.compile(
    r"(?:¥|￥|RMB|CNY|yuan)\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:yuan|RMB|CNY|renminbi)",
    re.I,
)
DOLLAR_RE = re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:dollars?|USD)", re.I)
EURO_RE = re.compile(r"€\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:euros?|EUR)", re.I)
NEGATION_VALUE_RE = re.compile(
    r"\b(?:no\s+more(?! than)|no\s+longer|not\s+any\s+more|without|instead\s+of)\s+"
    r"(?:(?:drinks?|drinking|uses?|using|eats?|eating|likes?|enjoy)\s+)?([A-Za-z]+)|"
    r"\b(?:do\s+not|don't|does\s+not|doesn't|stopped)\s+(?:drink|use|eat|like)\s+([A-Za-z]+)",
    re.I,
)
VALUE_STOP_RE = re.compile(
    r"[,;:.!?]|\b(?:on|during|for|when|if|but|and|now|instead|anymore|any\s+more|no\s+more|"
    r"at|in|with|without|these\s+days)\b",
    re.I,
)
# 主语开头剥离的虚词: 冠词、also、助动词与时间介词。代词 (I / we) 是主语, 与中文的「我」一样
# 保留 —— 写入侧靠它把「工作日喝咖啡」和后来的「改喝牛奶」认成同一个主语的更正。
_LEADING = (
    r"^(?:(?:the|a|an|this|that|these|those|also|do|does|did|can|could|will|would|should|on|in|"
    r"for|from|since|during|at|by|with|to|of)(?:\s+|$))+"
)
_SUBJECT_TAIL = (
    r"\s+(?:of|to|on|in|for|the|a|an|is|are|was|were|has|have|do|does|did|may|might|will|would|"
    r"can|could|should)$"
)
SUBJECT_MAX = 24  # 英文词比汉字长 (reimbursement 一个词就 13 个字符)


def english(text: str) -> bool:
    """这一行是不是纯英文 (有拉丁字母、没有汉字); 含汉字的行仍走中文规则."""
    return bool(re.search(r"[A-Za-z]", text)) and not re.search(r"[\u4e00-\u9fff]", text)


def amount(text: str) -> str:
    """第一处金额, 写成「数字 + 币种」; 没有金额时为空串."""
    for pattern, unit in ((YUAN_RE, "元"), (DOLLAR_RE, "美元"), (EURO_RE, "欧元")):
        found = pattern.search(text)
        if found:
            number = next(group for group in found.groups() if group)
            return f"{number.replace(',', '')}{unit}"
    return ""


def _head(text: str) -> str:
    """主语短语: 第一个分句里主语边界 (最早的关系词 / 更新词 / 否定指向) 之前的部分."""
    first = re.split(r"[,;:.!?]", text, maxsplit=1)[0]
    starts = [
        match.start()
        for pattern in (
            RELATION_BELONGS_RE,
            RELATION_LIMIT_RE,
            RELATION_CLOSING_RE,
            RELATION_PREFERENCE_RE,
            RELATION_HOME_RE,
            REPLACE_RE,
            RETRACT_RE,
            NEGATION_VALUE_RE,
        )
        for match in pattern.finditer(first)
    ]
    return first[: min(starts) if starts else len(first)]


def _stripped(text: str) -> str:
    """主语短语去掉日期、范围词与开头的时间介词之后的剩余部分."""
    head = _head(text)
    for pattern in (
        re.compile(MONTH_DAY, re.I),
        re.compile(r"\b(?:from|since|starting(?:\s+in)?)\s+\d{4}\b", re.I),
        re.compile(rf"\b(?:on|during|in|at)?\s*(?:{DAYS})\b", re.I),
        MONTH_RE,
        MAY_RE,
        re.compile(r"\b(?:19|20)\d{2}\b"),
        YUAN_RE,
        DOLLAR_RE,
        EURO_RE,
        re.compile(r"\b(?:at|by|until|from)?\s*\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", re.I),
    ):
        head = pattern.sub(" ", head)
    head = re.sub(r"\s+", " ", head).strip()
    return re.sub(r"^(?:on|in|for|from|since|during|at|by)\s+", "", head, flags=re.I)


def extract_guards(text: str, *, month_from_date: bool) -> tuple[Guard, bool]:
    """从子句提取适用范围; 返回 (guard, narrowing). 范围词只认主语短语与显式限定里写明的."""
    pairs: list[tuple[str, str]] = []
    narrowing = bool(NARROW_RE.search(text))
    if DAY_CLASS_RE.search(text):
        pairs.append(("day_class", "workday"))
    if WEEKEND_RE.search(text):
        pairs.append(("day_class", "weekend"))
    if EXAM_WEEK_RE.search(text):
        pairs.append(("exam_week", "1"))
    month = None if month_from_date else month_of(text)
    if month is not None:
        pairs.append(("month", f"{month:02d}"))
    region = REGION_RE.search(_stripped(text))
    if region:
        pairs.append(("region", region.group(1).lower()))
    limited = CITY_LIMIT_RE.search(text)
    if limited and not region:
        pairs.append(("city", limited.group(1).lower()))
    return normalize_guard(pairs), narrowing


def extract_relation(text: str) -> str:
    """识别子句的关系词; 每个子句只取一个主关系, 找不到返回空串."""
    for pattern, relation in (
        (RELATION_BELONGS_RE, "belongs_to"),
        (RELATION_LIMIT_RE, "limit"),
        (RELATION_CLOSING_RE, "closing"),
        (RELATION_PREFERENCE_RE, "preference"),
        (RELATION_HOME_RE, "home"),
    ):
        if pattern.search(text):
            return relation
    return ""


def _tail(text: str, pattern: re.Pattern[str], limit: int) -> str:
    """关系词之后到第一个停用词 / 标点为止的值, 去掉动名词与冠词."""
    found = pattern.search(text)
    if not found:
        return ""
    piece = VALUE_STOP_RE.split(text[found.end() :], maxsplit=1)[0]
    piece = re.sub(
        r"^(?:(?:drinking|to\s+drink|drink|using|to\s+use|eating|to\s+eat|having|the|a|an|my|some)\s+)+",
        "",
        piece.strip(),
        flags=re.I,
    )
    return piece[:limit].casefold()


def extract_value(text: str, relation: str) -> str:
    """按关系提取裸值; 关系未知时退回按值形态 (金额 / 时刻) 提取."""
    if relation == "belongs_to":
        return ""
    found = amount(text)
    if relation == "limit":
        return found
    if relation == "closing":
        return clock(text)
    if relation == "preference":
        return _tail(text, RELATION_PREFERENCE_RE, 16)
    if relation == "home":
        return _tail(text, RELATION_HOME_RE, 24)
    return found or clock(text)


def extract_subject(text: str) -> str:
    """取主语: 主语短语去掉范围名、显式限定、冠词与代词之后剩下的部分.

    主语省略、只剩范围词或值形态 (月份 / 金额 / 时刻) 时返回空串, 由写入侧依据库内
    唯一候选做确定性继承。
    """
    head = REGION_RE.sub(" ", _stripped(text), count=1)
    limited = CITY_LIMIT_RE.search(head)
    if limited:
        head = head.replace(limited.group(0), " ")
    head = re.sub(_LEADING, "", head.strip(), flags=re.I)
    head = re.sub(_SUBJECT_TAIL, "", head.strip(" '\""))
    if not head or len(head) > SUBJECT_MAX or any(char.isdigit() for char in head):
        return ""
    # 与 FACT 路径同一写法 (它对主语和值做 casefold): 同一句话经两条路径落库后是同一个键。
    return head.casefold()


def signals(text: str) -> dict[str, bool]:
    """汇总子句的更正语气信号, 供范围决策使用."""
    return {
        "replace": bool(REPLACE_RE.search(text)),
        "narrow": bool(NARROW_RE.search(text)),
        "preserve": bool(PRESERVE_RE.search(text)),
        "uncertain": bool(UNCERTAIN_RE.search(MAY_RE.sub(" ", text))),
        "retract": bool(RETRACT_RE.search(text)),
        "also": bool(ALSO_RE.search(text)),
        "question": bool(QUESTION_RE.search(text)),
    }


def negated_value(text: str) -> str:
    """「no more coffee」点名的旧值; 无否定指向时为空."""
    negated = NEGATION_VALUE_RE.search(text)
    return next((group for group in negated.groups() if group), "") if negated else ""


__all__ = [
    "english",
    "extract_date_window",
    "extract_guards",
    "extract_relation",
    "extract_subject",
    "extract_value",
    "negated_value",
    "signals",
]
