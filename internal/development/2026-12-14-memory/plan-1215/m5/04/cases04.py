"""同一组原件、预算与手工必需短语。先固定样本再调用检索。"""

from dataclasses import dataclass, replace

from dmsa.memory.coding.models import CodingMemoryValidationError, SearchPolicy


def check(condition: bool, reason: str) -> None:
    """输入或实验条件不成立时停止比较。"""
    if not condition:
        raise CodingMemoryValidationError(reason)


@dataclass(frozen=True)
class Case:
    """每对只更换原件定位开关。"""

    name: str
    lang: str
    text: str
    query: str
    needs: dict[str, str]
    group: str = "normal"
    origin: str = "public_local"
    size: int = 1800
    overlap: int = 160
    chars: int = 4096
    tokens: int = 3200
    fault: str = ""

    def required(self) -> dict[str, tuple[int, int]]:
        """按唯一原文短语标注绝对半开区间。"""
        spans = {}
        for label, value in self.needs.items():
            check(self.text.count(value) == 1, self.name + " ambiguous " + label)
            start = self.text.index(value)
            spans[label] = (start, start + len(value))
        return spans

    def policy(self, switch: int) -> SearchPolicy:
        """固定核心、预算和切片设置。"""
        return SearchPolicy(
            scope_revision=1,
            support_state=1,
            source_span=switch,
            recheck=0,
            evidence_sets=0,
            chunk_size=self.size,
            chunk_overlap=self.overlap,
            max_chars=self.chars,
            max_tokens=self.tokens,
        )


# 仅复用已见 tests/test_span_wiring.py 中的公开原文和查询。
TARGET = "第四条　北京四月住宿标准为 650 元，仅四月有效。"
NEGATION = "试用期人员不适用。"
OVERSEAS = "第八条　海外员工住宿标准为 650 元。"
QUERY = "北京 四月 住宿 650 元"
NOTICE = (
    "关于调整差旅住宿标准的通知\n\n"
    "一、国内标准\n"
    "第一条　国内员工出差住宿上限为 500 元，自四月一日起执行。\n"
    "第二条　机票按实际经济舱票价报销。\n"
    "第三条　北京市内交通凭票据实报销。\n" + TARGET + "\n" + NEGATION + "\n"
    "第五条　报销材料需在次月十日前提交。\n"
    "第六条　出差审批由部门负责人签批。\n"
    "第七条　住宿发票须开具公司抬头。\n\n"
    "二、海外标准\n" + OVERSEAS + "\n"
    "第九条　海外机票按经济舱报销。\n"
    "第十条　海外出差须提前一周报备。\n"
    "五月起不再执行本通知。\n"
)
APPENDIX = (
    "\n三、附则\n"
    "第十一条　本通知由财务部负责解释。\n"
    "第十二条　以往规定与本通知不一致的，以本通知为准。\n"
    "第十三条　出差期间的餐饮补助按每人每天一百元标准执行，凭发票报销。\n"
    "第十四条　市内交通费在限额内据实报销，超出部分由个人承担。\n"
    "第十五条　住宿费用超标的部分需要提前申请，未经批准的不予报销。\n"
    "第十六条　参加会议的注册费凭通知与发票一并报销。\n"
    "第十七条　出差期间的保险费用由公司统一购买，个人不另行报销。\n"
    "第十八条　加班餐费按实际发生额报销，需附加班审批单。\n"
    "第十九条　培训期间的住宿与交通参照出差标准执行。\n"
    "第二十条　本办法自发布之日起施行，解释权归财务部。\n"
    "第二十一条　因私事延长出差天数的费用由个人自行承担。\n"
    "第二十二条　出差期间的通讯费在限额内据实报销。\n"
    "第二十三条　随行车辆的燃油费与过路费凭票据报销。\n"
    "第二十四条　出差归来后应在五个工作日内提交报销单据。\n"
    "第二十五条　逾期未报销的单据需说明原因并经审批。\n"
    "第二十六条　跨年度的报销单据按所属年度的标准执行。\n"
)


def _known() -> list[Case]:
    """已见的长短通知与三片金额。"""
    notice = Case(
        "notice_short",
        "zh",
        NOTICE,
        QUERY,
        {
            "heading": "一、国内标准",
            "condition": "500 元，自四月一日起执行。",
            "target": TARGET,
            "exception": NEGATION,
        },
        origin="m4_seen",
    )
    cross = Case(
        "cross",
        "zh",
        "背景。" * 64 + "北京四月。\n住宿上限为650元。" + "说明。" * 62 + "\n培训除外。",
        "北京四月住宿上限650元",
        {"condition": "北京四月。", "target": "住宿上限为650元。", "exception": "培训除外。"},
        size=200,
        overlap=0,
        origin="m4_seen",
    )
    return [notice, replace(notice, name="notice_long", text=NOTICE + APPENDIX), cross]


def _variants(lang: str) -> list[Case]:
    """固定事实并改变篇幅、句距与分片。年度干扰有不同值。"""
    if lang == "zh":
        needs = {
            "heading": "一、华南区夜班",
            "condition": "仅限正式员工。",
            "target": "2025年深圳夜班津贴为每晚85元。",
            "exception": "实习培训期间除外。",
        }
        query = "2025年深圳夜班津贴85元"
        before = "📋 记录\r\n2024年深圳夜班津贴为每晚60元。\r\n"
        filler = "登记表由档案室按月归档。"
        appendix = "\n二、表格说明\n"
    else:
        needs = {
            "heading": "# Northern branch",
            "condition": "Only permanent staff qualify.",
            "target": "The 2025 Oslo night allowance is EUR 85.",
            "exception": "Except during training.",
        }
        query = "Oslo night allowance 2025 EUR 85"
        before = "📋 Notes\r\nThe 2024 Oslo night allowance was EUR 60.\r\n"
        filler = "The office keeps the paper forms. "
        appendix = "\n# Appendix\n"
    body = "\r\n".join(needs.values())
    base = Case(lang + "_short", lang, before + body, query, needs)
    long = replace(
        base, name=lang + "_long", text=base.text + appendix + filler * (1000 // len(filler))
    )
    multiple = replace(
        long,
        name=lang + "_multi",
        size=420,
        overlap=48,
        text=before
        + filler * (370 // len(filler))
        + "\n"
        + body
        + appendix
        + filler * (1200 // len(filler)),
    )
    far = replace(
        long,
        name=lang + "_far",
        text=long.text.replace(
            needs["exception"], filler * (260 // len(filler)) + "\n" + needs["exception"]
        ),
    )
    natural = replace(
        long,
        name=lang + "_natural",
        text=before
        + filler * (1950 // len(filler))
        + "\n"
        + body
        + appendix
        + filler * (800 // len(filler)),
    )
    cases = [base, long, multiple, far, natural]
    for n in (599, 600, 601):
        # 用独立页脚保持每个长度的差异为一个字符。
        first = (
            base.text
            + appendix
            + filler * ((n - len(base.text) - len(appendix) - 2) // len(filler))
            + "\n"
        )
        cases.append(
            replace(base, name=f"{lang}_{n}", text=first + "-" * (n - len(first)), group="edge")
        )
    return cases


def cases() -> list[Case]:
    """预算上下沿、单处损坏与失权各自独立建库。"""
    items = _known()
    cross = items[-1]
    for lang in ("zh", "en"):
        items.extend(_variants(lang))
    for suffix, chars, tokens in (("fit", 343, 222), ("char", 342, 222), ("token", 343, 221)):
        items.append(
            replace(cross, name="cross_" + suffix, group="budget", chars=chars, tokens=tokens)
        )
    # 首轮之后的词序诊断单列，绝不回填正常组。
    inputs = {c.name: c for c in items}
    for name in ("en_multi", "en_natural", "en_long"):
        items.append(
            replace(
                inputs[name],
                name=name + "_year_first",
                group="diagnostic",
                query="2025 Oslo night allowance EUR 85",
            )
        )
    by_name = {c.name: c for c in items}
    for name, faults in (
        (
            "cross",
            (
                "head",
                "middle",
                "tail",
                "missing",
                "digest",
                "version",
                "unbound",
                "original",
                "clear",
            ),
        ),
        ("en_multi", ("tail", "version", "overlap")),
        ("zh_short", ("head", "version")),
        ("en_multi_year_first", ("tail", "version", "overlap")),
        ("zh_multi", ("overlap",)),
        ("en_long", ("head", "version")),
    ):
        for fault in faults:
            items.append(
                replace(by_name[name], name=name + "_" + fault, fault=fault, group="fault")
            )
    check(len({c.name for c in items}) == len(items), "duplicate input")
    for case in items:
        case.required()
    return items
