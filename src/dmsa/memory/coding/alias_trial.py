"""别名只扩展检索键，不写新原件。按原文命中后仍经过同一套版本和权限门控。"""

from contextvars import ContextVar

enabled = ContextVar("alias_trial", default=False)
_FAMILIES = (
    ("飞机", "航班", "机票"),
    ("酒店", "住宿", "客房"),
    ("动车", "高铁", "火车"),
    ("早饭", "早餐"),
    ("通勤", "上班", "上下班"),
    ("地铁", "轨道交通"),
    ("单车", "自行车"),
    ("开票", "发票", "票据"),
    ("租金", "房租"),
    ("备份", "备份副本", "数据副本"),
    ("名称", "名字", "叫什么"),
    ("地点", "位置", "哪里"),
    ("以前", "曾经", "原先", "过去"),
    ("目前", "如今", "现在"),
    ("走道", "过道"),
    ("订单号", "订单编号"),
    ("函数", "方法"),
    ("异常", "报错"),
    ("登录", "登入"),
)


def expand(text: str) -> list[str]:
    """同义词按固定顺序去重，精确原词先占预算。"""
    if not enabled.get():
        return []
    return list(
        dict.fromkeys(
            word
            for family in _FAMILIES
            if any(t in text for t in family)
            for word in family
            if word not in text
        )
    )[:12]
