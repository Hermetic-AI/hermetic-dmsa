"""从特定分区的位置记录核对撤销和恢复。"""

import re
from collections.abc import Mapping

_QUERY = re.compile(
    r"(?:请)?查([一-鿿]{2,16})(?:现在|当前)的([一-鿿]{2,10})位置[，,]"
    r"(?:别混进|不含|排除)([一-鿿]{2,16})。\s*(?:请)?只给该处现行安排[，,]"
    r"不要列(?:撤销|撤回)记录。?"
)


_WHERE = re.compile(
    r"([一-鿿]{2,16})现行([一-鿿]{2,10})在哪里[？?]请排除撤销安排和([一-鿿]{2,16})位置。"
    r"\s*请只给该处现行安排，不要列撤销记录。?"
)


def wants(query: str, *, day: str | None = None) -> bool:
    """只匹配明确分区的现行位置，不干预日期查询。"""
    return day is None and bool(_QUERY.fullmatch(query) or _WHERE.fullmatch(query))


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """核对同一区域、同一对象及事件顺序，禁止旧标记或其他区域代答。"""
    match = _QUERY.fullmatch(query) or _WHERE.fullmatch(query)
    if day or not match:
        return None
    area, item, excluded = match.groups()
    owner = ""
    chosen = ""
    revoked = False
    for key, text in rows.items():
        if area not in text:
            if re.search("全部|所有|全区", text) and re.search("撤销|取消|撤回", text):
                return ()
            continue
        if excluded in text or re.search("暂定|拟定|草案|不得|不再|仅限|[？?；;]", text):
            return ()
        head = re.match(rf"([一-鿿]{{0,18}}{area})(?:的)?", text)
        if not head or (owner and owner != head[1]):
            return ()
        owner = head[1]
        body = text[head.end() :].rstrip("。")
        field = item + r"(?:标记|位置)"
        if re.fullmatch(rf"(?:撤销|撤回|取消)了?(?:旧的)?{field}(?:安排)?", body):
            revoked, chosen = True, ""
        elif re.fullmatch(rf"恢复{field}(?:服务)?[，,](?:现)?改为[一-鿿0-9]+", body):
            if not revoked:
                return ()
            revoked, chosen = False, key
        elif re.fullmatch(rf"{field}(?:曾)?(?:定为|为|是)[一-鿿0-9]+", body):
            if revoked or chosen:
                return ()
            chosen = "" if "曾" in body else key
        elif item in text or re.search("撤销|撤回|取消", body):
            return ()
    return (chosen,) if chosen else ()
