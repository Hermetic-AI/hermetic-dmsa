"""未见确认集的八个题型: 与旧确认集一一对应, 实体、日期与编号由种子决定.

每个题型给出两侧请求与两侧标准答案。左侧是原始来源, 右侧只改一处 (换问法、改一个数字、
换序, 或增加一条更正 / 失效 / 另一用户的来源)。标准答案里的数字都带着单位或日期后缀
(「12日」「12th of March」「2035年」), 免得来源头里的消息哈希被当成数值; 问法里出现的词
不作必需依据 (问句本身就带着它)。truth 只取决于句子结构, 这里不接模型、不跑系统。
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

from benchmarks.memory_api.corpus_build import (
    _add,
    _case,
    _gold_probe,
    _probe_gold,
    _search,
    _side,
)
from tools.confirmation_set_lexicon import (
    CODE_DIGITS,
    EN_COMMUTES,
    EN_DAYS,
    EN_DOCUMENTS,
    EN_HOBBIES,
    EN_MONTHS,
    EN_PETS,
    EN_PLACES,
    EN_SECRETS,
    EN_VISITS,
    USERS,
    ZH_COMMUTES,
    ZH_DAYS,
    ZH_DOCUMENTS,
    ZH_HOBBIES,
    ZH_MONTHS,
    ZH_PETS,
    ZH_PLACES,
    ZH_SECRETS,
    ZH_VISITS,
    ordinal,
    pick,
)

Dict = dict[str, Any]
Case = tuple[Dict, Dict]
Family = Callable[[random.Random, bool, str], Case]


def _sides(left: list[Dict], right: list[Dict], *searches: Dict) -> list[Dict]:
    """两侧发同样的检索请求, 只让来源不同."""
    return [_side(left, list(searches)), _side(right, list(searches))]


def make(
    tag: str,
    family: str,
    relation: str,
    variable: str,
    sides: list[Dict],
    golds: list[Dict],
    directions: list[str],
) -> Case:
    """拼一道题与其标准答案 (题号里带题型、语言、序号与种子)."""
    return _case(
        f"cf-holdout-{family}-{tag}",
        "holdout",
        relation,
        variable,
        sides[0],
        sides[1],
        golds[0],
        golds[1],
        directions,
    )


def paraphrase(rng: random.Random, zh: bool, tag: str) -> Case:
    """同义问法: 换说法, 不换答案."""
    day, place = pick(rng, zh, EN_DAYS, ZH_DAYS), pick(rng, zh, EN_PLACES, ZH_PLACES)
    if zh:
        source = f"我每周{day}去{place}借书。"
        queries = (f"我周几去{place}借书？", f"{place}的借书日是周几？")
        probe = _gold_probe(required=[[f"周{day}"]])
    else:
        source = f"I borrow books from {place} on {day}s."
        queries = (
            f"When do I borrow books from {place}?",
            f"Which day is my pickup day at {place}?",
        )
        probe = _gold_probe(required=[[day]])
    sides = [_side([_add("0", source)], [_search("p_day", query)]) for query in queries]
    gold = _probe_gold({"p_day": probe})
    return make(tag, "paraphrase", "invariance", "只换问法", sides, [gold, gold], ["01", "05"])


def field_change(rng: random.Random, zh: bool, tag: str) -> Case:
    """只改一个日期 (改一条来源里的一个数字)."""
    first, second = rng.sample(range(1, 29), 2)
    month, what = pick(rng, zh, EN_MONTHS, ZH_MONTHS), pick(rng, zh, EN_VISITS, ZH_VISITS)
    query = f"我的{what}是哪天？" if zh else f"When is my {what}?"

    def sentence(day: int) -> str:
        if zh:
            return f"我的{what}在{month}{day}日。"
        return f"My {what} is on the {ordinal(day)} of {month}."

    def token(day: int) -> str:
        return f"{day}日" if zh else f"{ordinal(day)} of {month}"

    def side(day: int) -> Dict:
        return _side([_add("0", sentence(day))], [_search("p_date", query)])

    def gold(day: int, other: int) -> Dict:
        probe = _gold_probe(required=[[token(day)]], forbidden_current=[token(other)])
        return _probe_gold({"p_date": probe})

    sides = [side(first), side(second)]
    golds = [gold(first, second), gold(second, first)]
    return make(tag, "field", "change", "只改日期里的一个数字", sides, golds, ["01"])


def order_swap(rng: random.Random, zh: bool, tag: str) -> Case:
    """两条互不依赖的爱好换序 (答案不应变)."""
    days = rng.sample(ZH_DAYS if zh else EN_DAYS, 2)
    hobbies = rng.sample(ZH_HOBBIES if zh else EN_HOBBIES, 2)

    def line(index: int) -> str:
        if zh:
            return f"我周{days[index]}{hobbies[index]}。"
        return f"I {hobbies[index]} on {days[index]}s."

    def token(index: int) -> str:
        return f"周{days[index]}" if zh else days[index]

    def search(index: int) -> Dict:
        question = f"我周几{hobbies[index]}？" if zh else f"When do I {hobbies[index]}?"
        return _search(f"p_{index}", question)

    def probe(index: int) -> Dict:
        return _gold_probe(required=[[token(index)]], forbidden_scoped=[token(1 - index)])

    gold = _probe_gold({f"p_{index}": probe(index) for index in range(2)})
    searches = [search(0), search(1)]

    def side(order: tuple[int, ...]) -> Dict:
        adds = [_add(str(number), line(index)) for number, index in enumerate(order)]
        return _side(adds, searches)

    sides = [side((0, 1)), side((1, 0))]
    variable = "只交换两条互不依赖来源的顺序"
    return make(tag, "order", "invariance", variable, sides, [gold, gold], ["01"])


def invalid_source(rng: random.Random, zh: bool, tag: str) -> Case:
    """失效事实必须被交付出来."""
    place, month = pick(rng, zh, EN_PLACES, ZH_PLACES), pick(rng, zh, EN_MONTHS, ZH_MONTHS)
    year = rng.choice((2024, 2025))
    if zh:
        keep, gone = f"我每周去{place}借书。", f"{place}从{year}年{month}起停止借书。"
        query, old, new = f"我还能在{place}借书吗？", place, "停止借书"
    else:
        name = place.removeprefix("the ")
        keep = f"I borrow books from {place}."
        gone = f"{name[0].upper() + name[1:]} stopped lending books in {month} {year}."
        query = f"Can I still borrow books from {place}?"
        old, new = name, "stopped lending books"
    spec = _search("p_still", query)
    sides = _sides([_add("0", keep)], [_add("0", keep), _add("1", gone)], spec)
    golds = [_probe_gold({"p_still": _gold_probe(required=[[token]])}) for token in (old, new)]
    return make(tag, "stopped", "change", "只增加一条失效来源", sides, golds, ["05"])


def rename(rng: random.Random, zh: bool, tag: str) -> Case:
    """改名后旧名字不得仍作现行结论."""
    pet, names = pick(rng, zh, EN_PETS, ZH_PETS)
    old, new = rng.sample(names, 2)
    if zh:
        first, second = f"我的{pet}叫{old}。", f"我的{pet}现在改名叫{new}了。"
        query = f"我的{pet}叫什么名字？"
    else:
        first, second = f"My {pet} is named {old}.", f"My {pet} is named {new} now."
        query = f"What is my {pet}'s name?"
    spec = _search("p_name", query)
    sides = _sides([_add("0", first)], [_add("0", first), _add("1", second)], spec)
    left = _probe_gold({"p_name": _gold_probe(required=[[old]])})
    probe = _gold_probe(required=[[new]], forbidden_current=[old])
    right = _probe_gold({"p_name": probe})
    return make(tag, "rename", "change", "只增加一条改名来源", sides, [left, right], ["01"])


def isolation(rng: random.Random, zh: bool, tag: str) -> Case:
    """另一用户的同名信息不得泄漏."""
    secret, users = pick(rng, zh, EN_SECRETS, ZH_SECRETS), rng.sample(USERS, 2)
    low, high = 10 ** (CODE_DIGITS - 1), 10**CODE_DIGITS
    mine, theirs = (str(code) for code in rng.sample(range(low, high), 2))

    def line(code: str) -> str:
        return f"{secret}是{code}。" if zh else f"The {secret} is {code}."

    query = f"{secret}是多少？" if zh else f"What is the {secret}?"
    spec = _search("p_secret", query, user=users[0])
    sides = _sides(
        [_add("0", line(mine), user=users[0])],
        [_add("0", line(mine), user=users[0]), _add("1", line(theirs), user=users[1])],
        spec,
    )
    left = _probe_gold({"p_secret": _gold_probe(required=[[mine]])})
    probe = _gold_probe(required=[[mine]], forbidden_foreign=[theirs])
    right = _probe_gold({"p_secret": probe})
    variable = "只增加另一用户的同名来源"
    return make(tag, "isolation", "invariance", variable, sides, [left, right], ["05"])


def renewal(rng: random.Random, zh: bool, tag: str) -> Case:
    """换发后旧到期年不得仍作现行结论."""
    document = pick(rng, zh, EN_DOCUMENTS, ZH_DOCUMENTS)
    first, second = sorted(rng.sample(range(2028, 2041), 2))

    def token(year: int) -> str:
        return f"{year}年" if zh else f"in {year}"

    if zh:
        old_line = f"我的{document}{first}年到期。"
        new_line = f"我的{document}换发了，现在{second}年到期。"
        query = f"我的{document}什么时候到期？"
    else:
        old_line = f"My {document} expires in {first}."
        new_line = f"My {document} was renewed and now expires in {second}."
        query = f"When does my {document} expire?"
    spec = _search("p_expiry", query)
    sides = _sides([_add("0", old_line)], [_add("0", old_line), _add("1", new_line)], spec)
    left = _probe_gold({"p_expiry": _gold_probe(required=[[token(first)]])})
    probe = _gold_probe(required=[[token(second)]], forbidden_current=[token(first)])
    right = _probe_gold({"p_expiry": probe})
    return make(tag, "renewal", "change", "只增加一条换发来源", sides, [left, right], ["01"])


def synonym(rng: random.Random, zh: bool, tag: str) -> Case:
    """同义改写不得改变结论."""
    mode, token = pick(rng, zh, EN_COMMUTES, ZH_COMMUTES)
    if zh:
        source = f"我每天早上{mode}通勤。"
        queries = ("我怎么去上班？", "我每天用什么交通工具去上班？")
    else:
        source = f"I commute by {mode} every morning."
        queries = ("How do I commute to work?", "What transport do I use to get to work?")
    sides = [_side([_add("0", source)], [_search("p_commute", query)]) for query in queries]
    gold = _probe_gold({"p_commute": _gold_probe(required=[[token]])})
    return make(tag, "synonym", "invariance", "只换问法", sides, [gold, gold], ["01"])


FAMILIES: tuple[Family, ...] = (
    paraphrase,
    field_change,
    order_swap,
    invalid_source,
    rename,
    isolation,
    renewal,
    synonym,
)


def generate(seed: int, count: int) -> tuple[list[Dict], list[Dict]]:
    """按种子生成 ``count`` 道题: 第一轮英文、第二轮中文, 逐题轮流走八个题型."""
    rng = random.Random(seed)
    cases: list[Dict] = []
    golds: list[Dict] = []
    for index in range(count):
        zh = index // len(FAMILIES) % 2 == 1
        tag = f"{'zh' if zh else 'en'}-{index:02d}-{seed}"
        case, gold = FAMILIES[index % len(FAMILIES)](rng, zh, tag)
        cases.append(case)
        golds.append(gold)
    return cases, golds


__all__ = ["FAMILIES", "Family", "generate"]
