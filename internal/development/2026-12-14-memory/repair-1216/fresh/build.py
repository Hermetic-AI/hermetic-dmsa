"""独立出题，固定文字、时间、依据和变化因素。"""

from datetime import date, timedelta

from evidence import absence, pointers, rules
from kit import ROOT, Ask, Item, Side, encode

from benchmarks.memory_api.spec import CaseGold, CaseSpec, load_cases, load_gold, match_gold

TOPICS = (
    "画展报到点 河亭 竹屋 榆院 茶舍",
    "晨跑集合地 东坡 西堤 北港 南湾",
    "版画课教室 星阁 海阁 云阁 山阁",
    "寄样快递 蓝鸟 银燕 飞鱼 灰鲸",
    "读书会主持 石兰 安夏 邱晨 柳敏",
    "choir-venue Lotus Plum Iris Hazel",
    "ferry-stop Cliff Pebble Marsh Dune",
    "roster-editor Theo Sara Beau Willa",
    "catering-vendor Cinnamon Curry Lemon Nutmeg",
    "workshop-theme Weaving Etching Drawing Sewing",
)
EXTRA = (
    "戏剧节场务 南笛 池渔 夏霜 周杏",
    "采风住宿地 紫屋 斜街 白楼 青舍",
    "插画课主讲 徐蕾 安珂 方帆 吴黎",
    "碰面地标 云塔 木桥 花钟 沙滩",
    "剪辑软件 彩镜 声浪 幻光 芦荻",
    "orchard-guide Jade Mavis Mona Brian",
    "outreach-hub Willow Aspen Cedar Maple",
    "cake-flavor Almond Cocoa Berry Ginger",
    "quilting-group Lilac Amber Coral Jade",
    "stage-backdrop Glacier Forest Canyon Oasis",
)


def versions(x: Item) -> tuple[CaseSpec, CaseGold]:
    """新版本追加，以及最终版本相同但中间记录不同。"""
    m = x.family == 1
    t, a, b, c, d = (EXTRA if m else TOPICS)[x.i].split()
    t = t.replace("-", " ")
    q = x.tr(
        x.pick(f"主场的{t}以哪条为准？", f"查一下主场{t}。", f"主场{t}定的是哪个？"),
        x.pick(
            f"Which {t} applies to the main event?",
            f"Look up the main event {t}.",
            f"Find the main event's {t}.",
        ),
    )

    def msg(v: str, stage: int) -> str:
        """单条记录的版本措辞。"""
        return x.tr(
            f"主场{t}{('定为', '改为', '最终确定为')[stage]}{v}。",
            f"Main event {t} {('is', 'changed to', 'is now')[stage]} {v}.",
        )

    def side(v: str) -> Side:
        """始终按主场的修订序列回查。"""
        if m:
            rival = b if v == d else d
            return Side(
                (msg(a, 0), msg(v, 1), msg(c, 2)),
                Ask(q, (c,), (2,), old=(a, v), scoped=(rival,)),
                Ask(q, (v,), (1,), old=(a,), scoped=(c, rival), rev=2),
            )
        if v == a:
            return Side(
                (msg(a, 0),),
                Ask(q, (a,), (0,), scoped=(b,)),
                Ask(q, (a,), (0,), scoped=(b,), rev=1),
            )
        return Side(
            (msg(a, 0), msg(b, 1)),
            Ask(q, (b,), (1,), old=(a,)),
            Ask(q, (a,), (0,), scoped=(b,), rev=1),
        )

    return x.pair(
        side(a if not m else b),
        side(b if not m else d),
        "intermediate entry" if m else "append replacement",
        "invariance" if m else "history",
        x.tr(
            f"分场{t}定为{d if not m else '松泉'}。",
            f"Satellite event {t} is {'Raven' if m else d}.",
        ),
        x.tr("松泉", "Raven") if m else d,
    )


PEOPLE = (
    "陈遥 叶泉 宋河 登记借书证 发放纪念章",
    "唐榆 易航 崔晓 预约排练厅 领取戏服",
    "章茗 苏野 蓝莓 确认摊位 签收桌椅",
    "秦岩 沈芯 罗木 领取画册 登记门票",
    "齐真 柏笙 池明 提交海报 领取胸牌",
    "Ada Finn Grace book_the_piano collect_the_score",
    "Ruth Omar Julia archive_photos print_posters",
    "Jin Pia Ivan confirm_tours issue_tickets",
    "Lou Noel Zane reserve_seats assign_tables",
    "Lea Tom Sue schedule_rehearsals approve_costumes",
)


def grants(x: Item) -> tuple[CaseSpec, CaseGold]:
    """授权主体、委托链与撤销。"""
    a, b, c, verb, alt = PEOPLE[(x.i + x.family - 2) % 5 + (0 if x.zh else 5)].split()
    verb, alt = verb.replace("_", " "), alt.replace("_", " ")
    u, v = x.tr("甲馆", "North Hall"), x.tr("乙馆", "South Hall")

    def issue(who: str, to: str, act: str, site: str) -> str:
        """直接委托。"""
        return x.tr(
            x.pick(
                f"{who}允许{to}在{site}{act}",
                f"{who}授权{to}在{site}{act}",
                f"{who}委托{to}在{site}{act}",
            ),
            x.pick(
                f"{who} permits {to} to {act} at {site}",
                f"{who} authorizes {to} to {act} at {site}",
                f"{who} allows {to} to {act} at {site}",
            ),
        )

    original = issue(a, b, verb, u)
    question = x.tr(
        f"在{u}，{a}允许谁{verb}？只要对应的委托原句。",
        f"Whom did {a} authorize to {verb} at {u}? Quote just that grant.",
    )
    other = issue(a, c, alt, u)

    def direct(t: str) -> Side:
        """受托人变化。"""
        other_recipient = issue(a, c, verb, u) if t == original else original
        return Side((t,), Ask(question, (t,), (0,), scoped=(other_recipient,)))

    if x.family == 2:
        return x.pair(
            direct(original), direct(issue(a, c, verb, u)), "recipient", "change", other, alt
        )
    if x.family == 3:
        root = x.tr(
            f"{a}授权{b}在甲馆和乙馆{verb}，可转委托",
            f"{a} grants {b} the right to {verb} at North Hall and South Hall "
            "with power to delegate",
        )
        q = x.tr(
            f"{c}经{b}从{a}获得在哪个馆{verb}的权限？请给两段授权原文。",
            f"Where can {c} {verb} under the delegation from {a} via {b}? "
            "Give both grants verbatim.",
        )

        def relay(site: str) -> Side:
            """末端只授权单馆。"""
            grant = issue(b, c, verb, site)
            other_grant = issue(b, c, verb, v if site == u else u)
            return Side(
                (root, grant), Ask(q, (grant,), (0, 1), limits=(root,), scoped=(other_grant,))
            )

        return x.pair(relay(u), relay(v), "delegated site", "change", issue(b, c, alt, u), alt)
    cancel = x.tr(
        f"{a}撤销了给{b}在{u}{verb}的授权", f"{a} revoked the permission for {b} to {verb} at {u}"
    )
    q = x.tr(
        f"查{a}给{b}在{u}{verb}的授权。只给最新决定的原句。",
        f"Find the latest decision by {a} about letting {b} {verb} at {u}. "
        "Quote only that decision.",
    )
    return x.pair(
        Side((original,), Ask(q, (original,), (0,), scoped=(cancel,))),
        Side((original, cancel), Ask(q, (cancel,), (1,), old=(original,))),
        "presence of revocation",
        "change",
        issue(a, b, verb, v),
        v,
    )


def dates(x: Item) -> tuple[CaseSpec, CaseGold]:
    """按日期取值，分别跨过含首日与含末日。"""
    end = x.family == 6
    pivot = date(2025, x.i + 1, 1) if not end else date(2024, x.i + 2, 1)
    prev = str(pivot - timedelta(days=1))
    stamp = str(pivot)
    if not end:
        t, a, b, _, d = EXTRA[(x.i + 2) % 5 + (0 if x.zh else 5)].split()
        t = t.replace("-", " ")
        initial = str(pivot - timedelta(days=45))
        first = x.tr(f"{initial}起，本期{t}为{a}。", f"Starting {initial}, this term's {t} is {a}.")
        second = x.tr(
            x.pick(f"自{stamp}起，本期{t}改为{b}。", f"本期{t}调整为{b}，生效日为{stamp}。"),
            x.pick(
                f"Effective {stamp}, this term's {t} changes to {b}.",
                f"This term's {t} will be {b} starting {stamp}.",
            ),
        )
        q = x.tr(
            f"只查指定日期有效的本期{t}，附生效日。",
            f"Which {t} applies this term on the requested date? "
            "Include only the applicable record and its start date.",
        )
        noise = x.tr(f"下期{t}定为{d}。", f"Next term's {t} is {d}.")

        def side(i: int, day: str) -> Side:
            """日期只匹配最近一次已生效的修订。"""
            return Side(
                (first, second),
                Ask(q, ((a, b)[i], (initial, stamp)[i]), (i,), old=((b, a)[i],), day=day),
            )

        return x.pair(side(0, prev), side(1, stamp), "valid_at", "change", noise, d)
    issuer, one, two, action, other = PEOPLE[x.i].split()
    action, other = action.replace("_", " "), other.replace("_", " ")
    before = x.tr(
        f"{issuer}授权{one}{action}，有效至{prev}（含当日）",
        f"{issuer} authorizes {one} to {action} through {prev} inclusive",
    )
    after = x.tr(
        f"自{stamp}起由{two}接替，获{issuer}授权{action}",
        f"From {stamp}, {issuer} authorizes {two} to take over and {action}",
    )
    texts = (before, after) if x.i % 3 == 0 else (after, before)
    q = x.tr(
        f"指定日期谁获{issuer}授权{action}？仅返回适用的授权原句。",
        f"Who may {action} for {issuer} on the specified day? "
        "Quote only the applicable authorization.",
    )

    def delegation(entry: str, day: str, invalid: str) -> Side:
        """从明确有效期选择单个受托人。"""
        return Side(texts, Ask(q, (entry,), (texts.index(entry),), old=(invalid,), day=day))

    return x.pair(
        delegation(before, prev, two),
        delegation(after, stamp, one),
        "valid_at",
        "change",
        x.tr(
            f"{issuer}授权洪文{other}，有效至{prev}。",
            f"{issuer} authorizes Blake to {other} through {prev}.",
        ),
        other,
    )


def generate() -> list[tuple[CaseSpec, CaseGold]]:
    """逐族编制并按公开协议验算。"""
    return [
        fn(Item(k, i))
        for k, fn in enumerate(
            (
                versions,
                versions,
                grants,
                grants,
                grants,
                dates,
                dates,
                rules,
                rules,
                pointers,
                absence,
                absence,
            )
        )
        for i in range(10)
    ]


def main() -> None:
    """将已验证的请求与答案分开输出并重读。"""
    all_pairs = generate()
    cases, gold = ROOT / "cases.jsonl", ROOT / "gold.jsonl"
    cases.write_bytes(encode([a for a, b in all_pairs]))
    gold.write_bytes(encode([b for a, b in all_pairs]))
    match_gold(load_cases(cases), load_gold(gold))


if __name__ == "__main__":
    main()
