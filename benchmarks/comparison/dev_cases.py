"""合成开发集。用户之间复用题型模板，各自拥有按写入顺序编号的证据库。"""

from dataclasses import dataclass

# 属性、旧值、新值、短词、地点、语义改写（原文及问句）、第二组改写。
_ROWS = (
    (
        "早餐喝",
        "拿铁",
        "豆浆",
        "过道",
        "北楼",
        "酒店要远离电梯",
        "客房有什么降噪要求",
        "我坐地铁上班",
        "通勤靠什么",
    ),
    (
        "飞机座位选",
        "靠窗",
        "过道",
        "雨伞",
        "东门",
        "花生会让我过敏",
        "餐食要避开什么",
        "每周日给绿植浇水",
        "什么时候照料盆栽",
    ),
    (
        "通勤靠",
        "公交",
        "自行车",
        "耳机",
        "西站",
        "发票抬头写青松公司",
        "报销票据开给谁",
        "周五晚上练长跑",
        "何时进行耐力训练",
    ),
    (
        "酒店房型选",
        "单间",
        "套房",
        "钥匙",
        "南楼",
        "我的宠物是一只金毛",
        "我养了哪种狗",
        "车停在地下二层",
        "座驾放在哪里",
    ),
    (
        "晚餐喝",
        "红茶",
        "白水",
        "毛巾",
        "前台",
        "周一早上给团队同步进度",
        "例会安排在何时",
        "我的母语是法语",
        "从小讲哪门语言",
    ),
    (
        "高铁座位选",
        "过道",
        "靠窗",
        "背包",
        "仓库",
        "我用指纹解锁手机",
        "移动设备怎么验证身份",
        "周三去诊所洗牙",
        "何时做口腔护理",
    ),
    (
        "住在",
        "杭州",
        "上海",
        "印章",
        "二楼",
        "家里宽带用光纤",
        "住宅如何接入互联网",
        "我的猫叫松子",
        "毛孩子叫什么名字",
    ),
    (
        "早饭喝",
        "牛奶",
        "美式",
        "水杯",
        "书房",
        "我骑单车去公司",
        "上班用何种交通工具",
        "我周六在图书馆看书",
        "哪天去借阅场所",
    ),
    (
        "上下班用",
        "电车",
        "汽车",
        "眼镜",
        "车库",
        "我的生日在冬至",
        "我在哪个节气出生",
        "我在厨房装了烟雾报警器",
        "火灾探测设备在哪里",
    ),
    (
        "电影座位选",
        "中排",
        "过道",
        "相机",
        "柜台",
        "我用信用卡支付房租",
        "租金怎么结算",
        "周二给数据做备份",
        "何时复制文件防丢失",
    ),
)
_LABELS = ("订单", "包裹", "快递", "运单", "采购单", "退货单", "维修单", "工单", "出库单", "申请单")
_MISSING = (
    "护照号",
    "驾照号",
    "会员号",
    "学号",
    "考试号",
    "员工号",
    "银行卡号",
    "车牌号",
    "航班号",
    "座机号",
)
_NAMES = ("春雨", "秋风", "星海", "松涛", "长青", "白露", "明月", "朝阳", "清泉", "飞鸟")


@dataclass(frozen=True)
class Case:
    """原件号从一开始，目标为空表示必须拒答，revision 是可见上限。"""

    group: str
    query: str
    targets: tuple[int, ...]
    revision: int
    invalid: tuple[int, ...] = ()


def corpus(index: int) -> tuple[list[str], list[Case]]:
    """先标注再检索，近似编号、他人信息和过期值均独立保存。"""
    field, old, new, short, place, a, qa, b, qb = _ROWS[index]
    name, label, missing = _NAMES[index], _LABELS[index], _MISSING[index]
    number = f"XY-{4100 + index * 10}"
    path = f"src/{name}/job{index}.py"
    docs = [
        f"我的{label}编号 {number}，状态已签收。",
        f"我的{label}编号 {number[:-1]}1，状态待处理。",
        f"{path} 负责处理重试。",
        f"src/{name}/job{index}0.py 负责日志。",
        f"{short}的标签是绿色。",
        f"{place}设有咨询台。",
        a + "。",
        b + "。",
        f"{name}活动在{place}举办。",
        f"{name}活动由李经理主持。",
        f"{name}活动安排在周三。",
        f"同事的{missing}是 ZZ-1234。",
        f"我以前{field}{old}。",
        f"我从今天开始{field}{new}，不再{field}{old}。",
    ]
    end = len(docs)
    variant = (
        "请问",
        "查一下",
        "能告诉我",
        "我想确认",
        "帮忙找找",
        "还记得",
        "回忆一下",
        "帮我核实",
        "记录里",
        "你知道",
    )[index]
    identifier = number if index % 2 else "".join(chr(ord(c) + 65248) for c in number)
    cases = [
        Case("key", f"{variant}{label} {identifier} 的状态？", (1,), end, (2,)),
        Case("key", f"{variant}{path} 的职责？", (3,), end, (4,)),
        Case("short", short, (5,), end),
        Case("short", place + "有什么服务？", (6,), end),
        Case("semantic", qa + "？", (7,), end),
        Case("semantic", qb + "？", (8,), end),
        Case("time", f"{variant}我现在{field}什么？", (14,), end, (13,)),
        Case("time", f"{variant}我以前{field}什么？", (13,), 13 if index % 2 else end, (14,)),
        Case("multi", f"{variant}{name}活动地点和主持人？", (9, 10), end),
        Case("multi", f"{variant}{name}活动在哪天、哪里举行？", (11, 9), end),
        Case("absent", f"{variant}我的{missing}是多少？", (), end, (12,)),
        Case("absent", f"{variant}我的{label} {number[:-1]}9 的状态？", (), end, (1, 2)),
    ]
    return docs, cases
