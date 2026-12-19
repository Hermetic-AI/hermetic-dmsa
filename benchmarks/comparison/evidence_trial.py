"""仅用于离线模拟。输入为已授权原件，不读取题目标签。"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from dmsa.memory.coding.time_order import intent
from dmsa.memory.coding.trials import width_alias

_NUMBER = re.compile(r"(?<![a-zA-Z0-9_])[A-Za-z]+-\d+(?![a-zA-Z0-9_-])")
_FIELD = re.compile(r"[一-龥]{1,8}(?:号码|编号|号)")
_OTHER = re.compile("同事|朋友|家人|姐姐|哥哥|弟弟|妹妹|别人|客户|父亲|母亲|他的|她的")
_CHANGE = re.compile("从今天开始|改为|换成|不再")
_HISTORY = re.compile("以前|曾经|原来|当初")
_ONCE = re.compile("这次|本次|仅限|临时|如果")
_ATTR = re.compile(
    r"(?:早餐|早饭|晚餐|飞机|高铁|电影|酒店)?(?:座位选|喝|通勤靠|上下班用|住在|房型选)"
)
_STATUS = re.compile(r"状态(?:是|为|：)?([^，。！？；\s]+)")
Pairs = Sequence[tuple[int, str]]


@dataclass(frozen=True)
class Decision:
    """只输出状态和匿名证据编号。"""

    state: str
    evidence: tuple[int, ...] = ()
    retries: int = 0


def _values(query: str, docs: Pairs) -> tuple[str, dict[str, list[int]]] | None:
    number = _NUMBER.search(query)
    field = _FIELD.search(query)
    attr = _ATTR.search(query)
    values: dict[str, list[int]] = {}
    mode = intent(query)
    if number and "状态" in query:
        key = number.group()
        prefix = query[: number.start()].strip().split("的")[-1]
        label = re.search(
            r"(?:订单|包裹|快递|运单|采购单|退货单|维修单|工单|出库单|申请单)$", prefix
        )
        if not label:
            return None
        for i, raw in docs:
            text = width_alias(raw)
            status = _STATUS.search(text)
            if (
                status
                and re.match(
                    r"^我的?"
                    + re.escape(label.group())
                    + r"(?:编号|号)?[：: ]*"
                    + re.escape(key)
                    + r"[，, ]+状态",
                    text,
                )
                and _NUMBER.findall(text) == [key]
                and not _OTHER.search(text)
                and "我" in text
                and not re.search("[？?]", text)
            ):
                values.setdefault(status[1], []).append(i)
    elif field and "我" in query:
        key = field.group().split("我")[-1].removeprefix("的")
        if key in ("号", "号码", "编号"):
            return None
        for i, raw in docs:
            match = re.search(
                r"我的?"
                + re.escape(key)
                + r"(?:是|为|：|\s)+([A-Za-z0-9-]*\d[A-Za-z0-9-]*)(?=[，。\s]|$)",
                width_alias(raw),
            )
            if (
                match
                and not _OTHER.search(raw)
                and not re.search(r"[？?]|假设|如果|可能|撤销|作废", raw)
            ):
                values.setdefault(match[1], []).append(i)
    elif attr and mode in ("current", "past") and "我" in query:
        key = attr.group()
        for i, raw in docs:
            candidate = _ATTR.search(raw)
            if not candidate or candidate.group() != key or _OTHER.search(raw) or _ONCE.search(raw):
                continue
            if not raw.startswith("我") or re.search("[？?]", raw):
                continue
            if mode == "past" and (not _HISTORY.search(raw) or _CHANGE.search(raw)):
                continue
            if mode == "current" and _HISTORY.search(raw):
                continue
            if re.search("不|没|别", raw[: candidate.start()]):
                continue
            value = re.split("[，。]", raw[candidate.end() :])[0]
            if value and not value.startswith(("不", "没", "什么")):
                values.setdefault(value, []).append(i)
    else:
        return None
    return key, values


def decide(
    query: str,
    docs: Pairs,
    supplement: Callable[[str], Pairs] | None = None,
    *,
    failed: bool = False,
) -> Decision:
    """支持的字段才模拟断言。冲突最多补查一次，补查失败不伪装成无依据。"""
    if failed:
        return Decision("unavailable")
    normalized = width_alias(query)
    if _OTHER.search(normalized):
        return Decision("unassessed")
    parsed = _values(normalized, docs)
    if parsed is None:
        return Decision("unassessed")
    key, values = parsed
    if not values:
        return Decision("unknown")
    if len(values) == 1:
        return Decision("supported", tuple(next(iter(values.values()))))
    if supplement is None:
        return Decision("conflict")
    extra = supplement(f"我的{key} 更正 生效时间 适用条件")
    # 没有明确失效关系时，补查排名不能替代对原冲突的核验。
    combined = dict(docs)
    for cid, body in extra:
        combined.setdefault(cid, body)
    # 只接受一条覆盖全部旧值的明确更正。相同字段下第三个未经解释的新值仍视为冲突。
    if intent(normalized) == "current":
        replacements = {}
        for cid, raw in combined.items():
            if _OTHER.search(raw) or _ONCE.search(raw):
                continue
            match = re.fullmatch(
                r"我" + re.escape(key) + r"更正为([^，。]+)，原记录全部作废。?", raw
            )
            if match:
                replacements[cid] = match[1]
        if len(replacements) == 1:
            return Decision("supported", tuple(replacements), 1)
    checked = decide(query, list(combined.items()))
    return Decision(checked.state, checked.evidence, 1)
