"""中文断言提取的词表与子句级模式: 只认句中写明的范围和更新词.

本模块只包含确定性正则与提取函数, 不读库、不做语义推断. 范围取值
(城市、区域名) 全部来自输入文本, 这里没有任何地名清单; 「仅/限/属于」
等模式识别的是语法结构而不是具体词汇所指.

首版支持面 (开发提示词 01 第 3 步): 中文工作日/周末偏好、显式金额修订、
带起止日期的临时例外; 识别主语省略、逗号分句、否定、也喜欢、可能改、
仅限和「其他不变」.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from dmsa.memory.kernel.scope_guards import Guard, normalize_guard

# ---- 更正语气词表 -------------------------------------------------

# 明确替换: 同范围内旧表述被取代.
REPLACE_RE = re.compile(r"改为|改成|改到|改喝|改用|改发|延到|延长到|换成|调整为|不再|改回")
# 范围收窄词: 新断言只覆盖旧范围的更窄部分.
NARROW_RE = re.compile(r"仅|只限|限定|只针对|只适用|例外|期间|特别规定")
# 显式保留词: 其余范围照旧.
PRESERVE_RE = re.compile(r"照旧|不变|维持原|其余|其他|一如既往")
# 不确定语气: 不得覆盖已确认的值.
UNCERTAIN_RE = re.compile(r"可能|或许|大概|考虑|打算|听说|要不要|待定")
# 显式撤回: 撤销对象必须显式给出主语.
RETRACT_RE = re.compile(r"作废|废除|全部取消|一律取消|不再有效|整体失效")
# 并存词: 明确表示额外增加.
ALSO_RE = re.compile(r"也喜欢|也爱|也可以|也想加|另外喜欢")
# 疑问句: 未决定, 不覆盖.
QUESTION_RE = re.compile(r"[?？]\s*$")


DAY_CLASS_RE = re.compile(
    r"工作日|平时|周一|周二|周三|周四|周五|星期一|星期二|星期三|星期四|星期五"
)
WEEKEND_RE = re.compile(r"周末|周六|周日|星期六|星期日|双休")
EXAM_WEEK_RE = re.compile(r"考试周")
_DIRECTIVE = r"(?:仅|只)(?:摘录|提取|引用|查|取|给出|列出|返回|回答|提供|显示|输出|保留|说明)"
# 「X出差」「X地区」中的 X 是输入给定的范围名, 不做地名推断.
REGION_SUFFIX_RE = re.compile(r"^([\u4e00-\u9fffA-Za-z]{1,8}?)(?:出差|地区|区域|范围)")
# 不把查询指令当作地点。明确班次单列，其他显式限定保留既有 city 语义。
CITY_LIMIT_RE = re.compile(
    rf"(?!{_DIRECTIVE})(?:仅|只)(?!用)"
    r"(?:限定了?|限|针对|适用)?([\u4e00-\u9fffA-Za-z]{1,8})"
)
MONTH_RE = re.compile(r"([0-9一二三四五六七八九十两]{1,3})月(?!日)")


RELATION_BELONGS_RE = re.compile(r"属于|隶属于|归入")
RELATION_LIMIT_RE = re.compile(r"(?:住宿)?上限|标准|报销|额度|预算")
RELATION_CLOSING_RE = re.compile(r"闭馆|关门|打烊|停止营业|营业到|开放到")
# 排除否定指向和「借用」「费用」等复合词，主语边界与关系识别须一致。
_PREFERENCE = r"喜欢|爱喝|爱用|偏好|(?<![不再])喝|(?<![不借租占费适引聘])用"
RELATION_PREFERENCE_RE = re.compile(_PREFERENCE)
RELATION_HOME_RE = re.compile(r"住在|搬到|搬到了|移居|迁居")
# 主语边界: 关系词、替换词或否定指向中最早出现的位置之前是主语.
SUBJECT_BOUNDARY_RE = re.compile(
    r"属于|隶属于|归入|上限|标准|报销|额度|预算|闭馆|关门|打烊|停止营业|"
    rf"营业到|开放到|{_PREFERENCE}|住在|搬到|搬到了|"
    r"移居|迁居|改为|改成|改到|改喝|改用|改发|延到|延长到|换成|调整为|不再|改回|"
    r"作废|废除|全部取消|一律取消|不再有效|整体失效"
)
AMOUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:元|块钱|块|万)")
TIME_RE = re.compile(
    r"(?:早上|上午|中午|下午|晚上|夜里|晚)?\s*([0-9一二三四五六七八九十两]{1,3})[点时](?:半)?"
)
DATE_RANGE_RE = re.compile(
    r"(?:(\d{4})年)?\s*(\d{1,2})月(\d{1,2})日(?:起)?\s*(?:到|至|直到|起至)\s*"
    r"(?:(\d{4})年)?\s*(\d{1,2})月(\d{1,2})日"
)
DATE_POINT_RE = re.compile(r"(?:(\d{4})年)?\s*(\d{1,2})月(\d{1,2})日(?:起)?")
ISO_RANGE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})\s*(?:到|至|起至|until|through)\s*(\d{4}-\d{2}-\d{2})"
)
ISO_POINT_RE = re.compile(r"(?:从|自|since)?\s*(\d{4}-\d{2}-\d{2})(?:起)?")
YEAR_FROM_RE = re.compile(r"(?:从|自|自打)?\s*(\d{4})年(?:起|开始|以来)")
NEGATION_VALUE_RE = re.compile(r"不再(?:喝|用|吃|喜欢)?([\u4e00-\u9fffA-Za-z]{1,8})")
CN_DIGITS = {key: n for n, key in enumerate("一二三四五六七八九十", 1)}
CN_DIGITS["两"] = 2
_NON_SUBJECT = "考试周期间 考试周 工作日 平时 周末 周六 周日 每天 每日 全部 所有 一律 开放安排 安排"
_TRIM_WORDS = tuple(_NON_SUBJECT.split())

SUBJECT_MAX = 12


def cn_number(token: str) -> int | None:
    """把「八/10/12」这类简短数字转成整数; 解析失败返回 None."""
    token = token.strip()
    if token.isdigit():
        return int(token)
    if token in CN_DIGITS:
        return CN_DIGITS[token]
    if len(token) == 2 and token[0] == "十":
        tail = CN_DIGITS.get(token[1])
        return 10 + (tail or 0)
    if len(token) == 2 and token[1] == "十":
        head = CN_DIGITS.get(token[0])
        return head * 10 if head else None
    if len(token) == 3 and token[1] == "十":
        head, tail = CN_DIGITS.get(token[0]), CN_DIGITS.get(token[2])
        if head and tail:
            return head * 10 + tail
    return None


def extract_guards(text: str, *, month_from_date: bool) -> tuple[Guard, bool]:
    """从子句提取适用范围; 返回 (guard, narrowing).

    ``month_from_date`` 为 True 时文本已给出完整起止日期, 不再把「X月」
    重复提为 month 维度, 避免同一范围双重表达.
    """
    pairs: list[tuple[str, str]] = []
    narrowing = bool(NARROW_RE.search(text))
    if DAY_CLASS_RE.search(text):
        pairs.append(("day_class", "workday"))
    if WEEKEND_RE.search(text):
        pairs.append(("day_class", "weekend"))
    if EXAM_WEEK_RE.search(text):
        pairs.append(("exam_week", "1"))
    if not month_from_date:
        found = MONTH_RE.search(text)
        if found:
            month = cn_number(found.group(1))
            if month is not None and 1 <= month <= 12:
                pairs.append(("month", f"{month:02d}"))
    topic = re.sub(rf"^{_DIRECTIVE}", "", text.strip())
    region = REGION_SUFFIX_RE.match(topic)
    if region and topic != text.strip() and region.group().endswith("范围"):
        region = None
    if region:
        pairs.append(("region", region.group(1)))
    limited = CITY_LIMIT_RE.search(text)
    if limited and limited.group(1) and not region:
        name = limited.group(1)
        pairs.append(("shift" if name.endswith("班") else "city", name))
    return normalize_guard(pairs), narrowing


def extract_date_window(text: str, default_year: int) -> tuple[str, str, bool]:
    """提取子句的起止日期窗口; 时间区间左闭右开.

    「到X月X日」含当天, 因此右端点加一天; 只有起点时终点为空表示无界.
    返回 (valid_from, valid_to, found); 未找到日期时三个值均为空/False.
    """
    iso_range = ISO_RANGE_RE.search(text)
    if iso_range:
        try:
            start = date.fromisoformat(iso_range.group(1))
            end = date.fromisoformat(iso_range.group(2)) + timedelta(days=1)
        except ValueError:
            return "", "", False
        return start.isoformat(), end.isoformat(), True
    matched = DATE_RANGE_RE.search(text)
    if matched:
        y1, m1, d1, y2, m2, d2 = (int(g) if g else 0 for g in matched.groups())
        start_year = y1 or default_year
        end_year = y2 or (start_year if (m2, d2) >= (m1, d1) else start_year + 1)
        try:
            start = date(start_year, m1, d1)
            end = date(end_year, m2, d2) + timedelta(days=1)
        except ValueError:
            return "", "", False
        return start.isoformat(), end.isoformat(), True
    iso_point = ISO_POINT_RE.search(text)
    if iso_point:
        try:
            start = date.fromisoformat(iso_point.group(1))
        except ValueError:
            return "", "", False
        return start.isoformat(), "", True
    point = DATE_POINT_RE.search(text)
    if point:
        year = int(point.group(1)) if point.group(1) else default_year
        try:
            start = date(year, int(point.group(2)), int(point.group(3)))
        except ValueError:
            return "", "", False
        return start.isoformat(), "", True
    year_only = YEAR_FROM_RE.search(text)
    if year_only:
        return f"{year_only.group(1)}-01-01", "", True
    return "", "", False


def extract_relation(text: str) -> str:
    """识别子句的关系词; 每个子句只取一个主关系, 找不到返回空串."""
    if RELATION_BELONGS_RE.search(text):
        return "belongs_to"
    if RELATION_LIMIT_RE.search(text):
        return "limit"
    if RELATION_CLOSING_RE.search(text):
        return "closing"
    if RELATION_PREFERENCE_RE.search(text):
        return "preference"
    if RELATION_HOME_RE.search(text):
        return "home"
    return ""


def extract_value(text: str, relation: str) -> str:
    """按关系提取裸值; 关系未知时退回按值形态 (金额/时间) 提取."""
    if relation == "belongs_to":
        return ""
    amount = AMOUNT_RE.search(text)
    if relation == "limit" and amount:
        return f"{amount.group(1)}元"
    if relation == "closing":
        time_match = TIME_RE.search(text)
        if time_match:
            return time_match.group(0).strip()
    if relation == "preference":
        preference = RELATION_PREFERENCE_RE.search(text)
        if preference:
            tail = re.split(r"[。, ，; ；]", text[preference.end() :])[0]
            for word in ("考试周期间", "考试周", "工作日", "平时", "周末", "周六", "周日"):
                tail = tail.replace(word, "")
            tail = re.sub(r"^(?:在|把|改|到|延|为|喝|用|吃|也|喜欢|爱|求|需|要)+", "", tail)
            if tail:
                return tail[:16]
        return ""
    if relation == "home":
        home = RELATION_HOME_RE.search(text)
        if home:
            tail = re.split(r"[。, ，; ；]", text[home.end() :])[0].strip()
            if tail:
                return tail[:24]
        return ""
    # 关系省略: 退回按值形态提取, 供写入侧做确定性关系继承.
    if amount:
        return f"{amount.group(1)}元"
    time_match = TIME_RE.search(text)
    if time_match:
        return time_match.group(0).strip()
    return ""


def _trim(text: str, chars: str) -> str:
    """剥离首尾的给定字符集合 (B005: 多字符 strip 有误导性, 改为循环)."""
    return re.sub(f"^[{re.escape(chars)}]+|[ {re.escape(chars)}]+$", "", text)


def extract_subject(text: str) -> str:
    """取主语: 第一个关系/替换/否定词之前的部分, 剥掉日期、范围词与值形态.

    主语省略、剥完只剩范围词或值形态 (月份/金额/时间) 时返回空串, 由写入
    侧依据库内唯一候选做确定性继承.
    """
    head_text = re.split(r"[,，;；。]", text, maxsplit=1)[0]
    boundary = SUBJECT_BOUNDARY_RE.search(head_text)
    head = head_text[: boundary.start()] if boundary else head_text
    region = REGION_SUFFIX_RE.match(head.strip())
    if region and region.group(1):
        head = head.strip()[len(region.group(0)) :]
    head = CITY_LIMIT_RE.sub("", head, count=1)
    head = re.sub(r"^(?:在|从|自|于|也|原|原有|原先|以前|之前)", "", head).strip()
    for word in _TRIM_WORDS:
        head = head.replace(word, "")
    head = TIME_RE.sub("", head)
    head = DATE_RANGE_RE.sub("", head)
    head = DATE_POINT_RE.sub("", head)
    head = YEAR_FROM_RE.sub("", head)
    head = MONTH_RE.sub("", head)
    head = AMOUNT_RE.sub("", head)
    head = _trim(head, " , ，; ；。在的为把让")
    if not head or len(head) > SUBJECT_MAX:
        return ""
    if head.isdigit() or any(char.isdigit() for char in head):
        return ""
    if DAY_CLASS_RE.search(head) or WEEKEND_RE.search(head):
        return ""
    if UNCERTAIN_RE.search(head) and len(head) <= 4:
        return ""
    return head


def signals(text: str) -> dict[str, bool]:
    """汇总子句的更正语气信号, 供范围决策使用."""
    return {
        "replace": bool(REPLACE_RE.search(text)),
        "narrow": bool(NARROW_RE.search(text)),
        "preserve": bool(PRESERVE_RE.search(text)),
        "uncertain": bool(UNCERTAIN_RE.search(text)),
        "retract": bool(RETRACT_RE.search(text)),
        "also": bool(ALSO_RE.search(text)),
        "question": bool(QUESTION_RE.search(text)),
    }


def negated_value(text: str) -> str:
    """「不再喝咖啡」点名的旧值; 无否定指向时为空."""
    negated = NEGATION_VALUE_RE.search(text)
    return negated.group(1) if negated else ""
