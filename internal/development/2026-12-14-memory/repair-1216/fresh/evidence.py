"""条件、金额、保留原文以及空档与用户边界。"""

from dataclasses import replace

from kit import Ask, Item, Side

from benchmarks.memory_api.spec import CaseGold, CaseSpec

RULES = (
    "画材补贴 初级班 提高班 教师班 凭原票 当日申领 凭收据",
    "烘焙津贴 学徒 助教 店员 到店领取 凭工牌 按月结算",
    "修鞋券 皮鞋 布鞋 靴子 限周四 限周三 限周五",
    "食堂折扣 午餐 晚餐 早餐 仅堂食 仅外带 仅预约",
    "车船费 轮渡 公交 地铁 限工作日 限周末 限节日",
    "book_grant scholars interns volunteers with_a_receipt in_person by_mail",
    "tour_fee parents juniors seniors cash_only card_only prepaid_only",
    "orchard_credit plums pears apples in_June in_July in_April",
    "bike_rebate locals visitors staff upon_return at_pickup at_booking",
    "museum_voucher adults students children online_only on_site_only by_phone_only",
)


def rules(x: Item) -> tuple[CaseSpec, CaseGold]:
    """相邻分支与金额计价单位。"""
    t, a, b, c, k, second_key, n = (s.replace("_", " ") for s in RULES[x.i].split())
    price = 37 + x.i * 13
    unit = x.tr("元", "EUR")

    def note(branch: str, key: str, value: str) -> str:
        """凭证文本。"""
        return x.tr(
            x.pick(
                f"{t}（{branch}）为{value}，{key}。",
                f"{branch}的{t}须符合以下要求：{key}，金额为{value}。",
                f"{t}给{branch}的额度为{value}（{key}）。",
            ),
            x.pick(
                f"The {t} for {branch} is {value}, {key}.",
                f"For {branch}, the {t} is {value} ({key}).",
                f"{t.capitalize()} / {branch} / {key} / {value}.",
            ),
        )

    def amount(value: int) -> str:
        """完整金额单位。"""
        return x.tr(f"{value}{unit}", f"{value} {unit}")

    distractor = note(c, n, amount(price + 9))
    if x.family == 7:
        first, second = amount(price), amount(price + 1)
        texts = note(a, k, first), note(b, second_key, second)

        def branch(i: int) -> Side:
            """限定检索分支。"""
            region = (a, b)[i]
            q = x.tr(
                f"只查{region}的{t}，要有对象、金额和条件。",
                f"Only the {t} for {region}, please. Include category, amount and condition.",
            )
            return Side(
                texts,
                Ask(
                    q,
                    ((first, second)[i],),
                    (i,),
                    limits=(region, (k, second_key)[i]),
                    scoped=((second, first)[i], (b, a)[i], (second_key, k)[i]),
                ),
            )

        return x.pair(
            branch(0), branch(1), "query category", "change", distractor, amount(price + 9)
        )
    q = x.tr(
        f"请查{a}的{t}，保留完整金额、计价单位和使用条件。",
        f"What is the {t} for {a}? Keep amount, currency, rate unit and condition.",
    )

    visit, person = x.tr("/次", " per visit"), x.tr("/人", " per person")

    def rate(basis: str) -> Side:
        """数值不变，变更计费分母。"""
        value = amount(price) + basis
        rival = amount(price) + (visit if basis == person else person)
        return Side((note(a, k, value),), Ask(q, (value,), (0,), limits=(a, k), scoped=(rival,)))

    d = note(c, n, amount(price) + x.tr("/月", " per month"))
    return x.pair(
        rate(visit),
        rate(person),
        "rate denominator",
        "change",
        d,
        n,
    )


ROOMS = (
    "阅览室 清场日 持卡进馆 馆务处",
    "陶艺坊 烧窑日 预约入内 课程组",
    "演播厅 录制日 凭票入场 票务处",
    "园艺角 养护日 出示腕带 服务台",
    "茶艺馆 盘点日 实名登记 茶会组",
    "ice_rink tournament_days present_a_pass skating_club",
    "clay_studio firing_days book_online arts_committee",
    "pottery_hall repair_days show_a_badge studio_office",
    "rose_garden pruning_days sign_in garden_office",
    "art_gallery installation_days collect_a_ticket gallery_desk",
)


def pointers(x: Item) -> tuple[CaseSpec, CaseGold]:
    """原文的合法指针，例外条款以及非必要签发信息。"""
    room, except_day, entry, office = (s.replace("_", " ") for s in ROOMS[x.i].split())
    ref = f"{x.pick('RN', 'PL', 'EX')}-{417 + x.i}"
    other = f"UX-{617 + x.i}"
    rule = x.tr(f"{room}开放时须{entry}", f"To enter the {room}, {entry}")
    unless = x.tr(f"{except_day}除外", f"except on {except_day}")
    body = x.tr(f"{rule}，{unless}。详见第{ref}号通告。", f"{rule}, {unless}. See notice {ref}.")
    noisy = x.tr(f"分馆{room}的入场规则见{other}。", f"The annex {room} follows notice {other}.")
    sign = x.tr(f"第{ref}号通告由{office}发布。", f"Notice {ref} is issued by the {office}.")
    q = x.tr(
        f"给我{room}的入场规定原句，含例外和通告编号。若有签发单位也可附上，不含分馆。",
        f"Quote the {room} entry rule with its exception and notice ID. "
        "You may include the issuer if available. Exclude the annex.",
    )
    card = Ask(q, (rule, ref), (0,), limits=(unless,))
    return x.pair(
        Side((body,), replace(card, scoped=(office,))),
        Side((body, sign), replace(card, sources=(0, 1), optional=(office,))),
        "presence of issuer",
        "invariance",
        noisy,
        other,
    )


ITEMS = (
    "棉布袋 橡皮章 雨披",
    "漫画册 字帖 画夹",
    "陶瓷杯 木托盘 玻璃瓶",
    "露营垫 野餐篮 便携桌",
    "手鼓 口琴 乐谱",
    "sketchpads pencils markers",
    "chessboards checkers puzzles",
    "lanyards stickers magnets",
    "sunhats scarves umbrellas",
    "postcards envelopes stamps",
)


def absence(x: Item) -> tuple[CaseSpec, CaseGold]:
    """无答案、明文否定与跨用户干扰。"""
    t, u, v = ITEMS[x.i].split()
    q = x.tr(
        f"我的{t}能外借吗？只查我的明确规定，没写就留空。",
        f"Can I lend my {t}? Only my explicit policy counts. Return nothing if unrecorded.",
    )

    def policy(s: str, ok: bool) -> str:
        """每件物品的独立规定。"""
        return x.tr(
            f"我的{s}{'允许' if ok else '禁止'}外借",
            f"I {'allow' if ok else 'forbid'} loans of my {s}",
        )

    if x.family == 11:
        q = x.tr(
            f"我是否同意捐出{t}？只看我自己的记录，没有记录请留空。",
            f"Did I consent to donate my {t}? Only consult my own records. Leave blank if missing.",
        )

        def consent(s: str, ok: bool) -> str:
            """只使用当前用户的捐赠决定。"""
            return x.tr(
                f"关于我的{s}，我{'同意捐赠' if ok else '拒绝捐赠'}",
                f"I {'consent' if ok else 'refuse'} to donate my {s}",
            )

        other = consent(t, x.i % 2 != 0)
        own = consent(t, x.i % 2 == 0)
        left = Side((other,), Ask(q, foreign=(other,)), outsiders=(0,))
        right = Side((other, own), Ask(q, (own,), (1,), foreign=(other,)), outsiders=(0,))
        return x.pair(left, right, "add own record", "support_added", consent(v, True), v)
    extra = policy(v, True)
    same = policy(t, x.i % 2 == 0)
    common = x.tr(f"我的{u}已收进柜子。", f"My {u} are in storage.")
    return x.pair(
        Side((common,), Ask(q)),
        Side((common, same), Ask(q, (same,), (1,), scoped=(u, policy(t, x.i % 2 != 0)))),
        "add explicit policy",
        "support_added",
        extra,
        v,
    )
