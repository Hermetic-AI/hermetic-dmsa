"""核对中文现行登记的主体、属性和值，不凭同一机构名放行。"""

import re

from dmsa.memory.kernel.verbatim_intent import clean_query

_QUESTION = re.compile(
    r"(?:请查|请问)?([一-鿿]{2,12}?)(?:现在使用|当前使用|现用|当前|现行(?:公告|通知)?)的"
    r"([一-鿿]{2,12}?)是(?:什么|谁)[？?]"
)
_CURRENT_RECORD = re.compile(
    r"(?:只查|只看)?(?:我当前的|当前的|我的)(?P<subject>[一-鿿]{2,16})[，,]"
    r"(?P<field>[一-鿿]{2,20}?)(?:是|有)?(?:什么|哪种|哪一个)?"
    r"(?P<kind>颜色|色彩|色标)[？?]"
)
_SHELF_RECORD = re.compile(
    r"(?:只查|查)(?:我)?当前的(?P<subject>[一-鿿]{2,16})(?:册|本|档|夹)，"
    r"(?P<field>[一-鿿]{2,20}?)(?:最后签成|当前签成|签成|登记为)(?:什么|哪种)?"
    r"(?P<kind>颜色|色彩|色标)[？?]"
)
_UNSAFE = re.compile(
    r"除外|限制|例外|日期|有效|签字|授权|审批|过期|失效|撤|改为|变更|更正|调整|取消|废止|曾经|原为|"
    r"不再|不适用|暂定|待定|未定|尚未|未确认|草稿|建议|如果|假如|[？?！!；;]"
)


def attribute_match(query: str, text: str) -> bool | None:
    """只处理一个明确问题和独立交付句，复杂条件保留给原有规则。"""
    if len(query) > 512 or len(text) > 600:
        return None
    core = clean_query(query)
    current = _CURRENT_RECORD.fullmatch(core)
    shelf = _SHELF_RECORD.fullmatch(core)
    if current or shelf:
        selected = shelf or current
        assert selected is not None
        subject, field = selected["subject"], selected["field"]
        if _UNSAFE.search(text) or re.search("未知|不详|未|不是|其他|不含", text):
            return False
        pattern = (
            rf"{re.escape(subject)}(?:册|本|档|夹|目录)?"
            rf"[。，,：: ]?{re.escape(field)}"
            rf"(?:的)?(?:色标|颜色|色彩)(?:为|是|登记为)[^。！？,，；;]+[。.]?"
        )
        return bool(re.fullmatch(pattern, text))
    if not (question := _QUESTION.fullmatch(core)):
        return None
    subject, field = question.groups()
    if _UNSAFE.search(core.rstrip("？?")) or re.search("和|与|或|及|金额|期限|条件", field):
        return None
    if _UNSAFE.search(text) or re.search("未知|不详|未填|不是|未公布|不确定|未确定|未登记", text):
        return False
    field = re.sub("时间$", "(?:时间|时刻)", field)
    return bool(
        re.fullmatch(
            rf"{subject}(?:的)?(?:现在|当前|现行|初版|首轮|早期|第一版|最新)?(?:公告|通知|(?:工艺|登记|记录|名|花名|乐|考勤|排班|值班)(?:簿|册|表|单))?(?:中登记|登记|记录|里写|将|把)?的?"
            rf"{field}(?:是|为|写为|记作|登记为|：)[^。，,、\n]{{1,30}}。?",
            text,
        )
    )
