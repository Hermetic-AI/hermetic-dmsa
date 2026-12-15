"""未见确认集生成器的词表: 中英文各一组实体槽位, 按种子取用.

只收与旧确认集同族的通用实体 (图书借阅 / 预约 / 爱好 / 宠物 / 密码 / 证件 / 通勤), 不含
任何开发样例里的地名、表名或金额。名字与编号都避开了会撞上来源头或常见英文单词的写法:
「Dot」「Max」这类会出现在别的词里的名字不收, 编号用六位数字 (四位数有千分之一左右的
概率撞上来源头里哈希的一段)。
"""

from __future__ import annotations

import random
from typing import Any

EN_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ZH_DAYS = ("一", "二", "三", "四", "五", "六", "日")
EN_PLACES = ("the city library", "the district library", "the university library")
ZH_PLACES = ("市图书馆", "区图书馆", "大学图书馆")
EN_MONTHS = ("March", "April", "June", "October")
ZH_MONTHS = ("3月", "4月", "6月", "10月")
EN_VISITS = ("dentist appointment", "doctor appointment", "eye test", "haircut")
ZH_VISITS = ("牙医预约", "体检预约", "验光预约", "理发预约")
EN_HOBBIES = ("run at the gym", "play chess", "play badminton", "attend a pottery class")
ZH_HOBBIES = ("在健身房跑步", "下棋", "打羽毛球", "上陶艺课")
EN_SECRETS = ("wifi password", "locker code", "garage pin", "bike lock code")
ZH_SECRETS = ("无线网络密码", "储物柜密码", "车库门密码", "自行车锁密码")
EN_DOCUMENTS = ("passport", "id badge", "driving licence", "insurance policy")
ZH_DOCUMENTS = ("护照", "工牌", "驾照", "保险单")
EN_PETS = (
    ("dog", ("Rex", "Bella", "Bruno", "Luna")),
    ("cat", ("Milo", "Nala", "Leo", "Coco")),
    ("rabbit", ("Snowy", "Pip", "Clover", "Daisy")),
)
ZH_PETS = (
    ("狗", ("多多", "咪咪", "球球", "豆豆")),
    ("猫", ("橘子", "小黑", "团子", "奶油")),
    ("兔子", ("雪球", "小白", "灰灰", "团团")),
)
# (说法, 标准答案里的词): 中文的说法前带动词, 答案只取交通工具本身。
EN_COMMUTES = (("subway", "subway"), ("bus", "bus"), ("bike", "bike"), ("car", "car"))
ZH_COMMUTES = (("坐地铁", "地铁"), ("坐公交", "公交"), ("骑自行车", "自行车"), ("开车", "开车"))
USERS = ("alice", "bob", "carol", "dave")
CODE_DIGITS = 6


def pick(rng: random.Random, zh: bool, english: tuple[Any, ...], chinese: tuple[Any, ...]) -> Any:
    """按语言取一个随机槽位."""
    return rng.choice(chinese if zh else english)


def ordinal(day: int) -> str:
    """1st / 2nd / 3rd / 4th … 21st / 22nd / 23rd."""
    if day % 100 in (11, 12, 13):
        return f"{day}th"
    return f"{day}{('th', 'st', 'nd', 'rd')[day % 10 if day % 10 < 4 else 0]}"


__all__ = [
    "CODE_DIGITS",
    "EN_COMMUTES",
    "EN_DAYS",
    "EN_DOCUMENTS",
    "EN_HOBBIES",
    "EN_MONTHS",
    "EN_PETS",
    "EN_PLACES",
    "EN_SECRETS",
    "EN_VISITS",
    "USERS",
    "ZH_COMMUTES",
    "ZH_DAYS",
    "ZH_DOCUMENTS",
    "ZH_HOBBIES",
    "ZH_MONTHS",
    "ZH_PETS",
    "ZH_PLACES",
    "ZH_SECRETS",
    "ZH_VISITS",
    "ordinal",
    "pick",
]
