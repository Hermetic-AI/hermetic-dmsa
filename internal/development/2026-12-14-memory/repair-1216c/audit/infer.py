"""C 批独立判读。依据两侧原文、请求人、指定修订和日期推断，不读取参考答案。"""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import date
from typing import Any

from checks import check

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, SideGold, SideSpec

# 逐题读表，确定书写者与其选择，再根据授权条款选择对应的意见。
VOTES = (
    "严葵 双鹭纹 梁西 水滴纹",
    "关瑾 米格纸 夏双 茧丝纸",
    "韩影 银贝 周瑛 铜鹤",
    "侯骏 渔翁吟 温穗 过山调",
    "唐珂 茄紫 宋仰 藤黄",
    "Maris badger Devon otter",
    "Ivo reed_engraving Etta coral_sketch",
    "Ruben almond_tart Gemma plum_fool",
    "Sven thistle Polly acorn",
    "Kaleb pearwood Anya hornbeam",
    "易骁 矢车菊 单枫 木芙蓉",
    "罗艺 枣泥酥 柳莹 桂花糕",
    "孟辛 羽扇 梅杉 纱灯",
    "姜韵 竹铃 卓林 布袋",
    "柏涛 海星 顾娅 石桥",
    "Lina Lantern_Waltz Tobin Meadow_Jig",
    "Dorian basalt Luz porphyry",
    "Enzo shadow_puppets Iris bell_choir",
    "Tessa copper_satin Jory lime_velvet",
    "Nico crescent Faye hexagon",
)
SIGNED = (
    "林妙 水鸟图 古城图",
    "汪苇 雁山梦 桂巷记",
    "范珂 栀子白 松叶绿",
    "徐樱 剑兰 洋桔梗",
    "邢涵 漆盒 玉印",
    "Jules carrot_cake pecan_pie",
    "Livia maple cork",
    "Ashwin striped_shirt denim_vest",
    "Rhys ladder hoop",
    "Viola berry_jam herbal_soap",
)


def control(case: CaseSpec) -> str:
    """把唯一变动还原后，两侧请求必须逐字段、逐顺序一致。"""
    left, right = case.left, deepcopy(case.right)
    var = case.variable
    if var in {"append_correction", "append_signed_decision", "withdraw_other_section"}:
        check(left.adds == right.adds[:-1] and left.searches == right.searches, case.case_id)
        return "append_one_add"
    a: dict[str, Any]
    b: dict[str, Any]
    if var in {"known_at_revision", "valid_at", "requested_group", "paraphrase"}:
        a = left.searches[-1]["request"]
        b = right.searches[-1]["request"]
        field = var if var in {"known_at_revision", "valid_at"} else "query"
        path = f"searches[{len(left.searches) - 1}].request.{field}"
    else:
        i = {"named_decider": 0, "transfer_of_authority": 1, "external_value": 1}[var]
        a = left.adds[i]["messages"][0]
        b = right.adds[i]["messages"][0]
        field = "content"
        path = f"adds[{i}].messages[0].content"
    check(a[field] != b[field], case.case_id)
    b[field] = a[field]
    check(left == right, case.case_id)
    return path


def answer(
    *need: str,
    limit: tuple[str, ...] = (),
    stale: tuple[str, ...] = (),
    scope: tuple[str, ...] = (),
    foreign: tuple[str, ...] = (),
    history: bool = False,
) -> ProbeGold:
    """各证据单独成组，明确空档、失效、作用域、身份和历史视角。"""
    return ProbeGold(
        required=tuple((v,) for v in need),
        limit_tokens=limit,
        forbidden_current=stale,
        forbidden_scoped=scope,
        forbidden_foreign=foreign,
        view="historical" if history else "current",
        allow_empty=not need,
    )


def number(text: str) -> str:
    """抽取带单位的数字，排除条款中的日期。"""
    m = re.search(r"[三五七]响|\d+ ?(?:分钟|毫米|公斤|[a-z]+|[盏篇枚元磅册张人壶份])", text)
    if not m:
        raise MemoryApiCaseError(text)
    return m[0]


def clause(text: str = "") -> str:
    """取出正文后面的条件，包含完整边界。"""
    return re.split(r"，|, | \(", text, maxsplit=1)[-1].removesuffix(").").rstrip("。.")


def dated(docs: list[str], query: str, family: str) -> ProbeGold:
    """根据起止日期而非录入顺序决定有效性。"""
    when = date.fromisoformat(query)
    matches = []
    other = []
    for item in docs:
        boundary = date.fromisoformat(re.findall(r"\d{4}-\d\d-\d\d", item)[0])
        start = family == "first_day" or (
            family == "tariff_turnover" and ("起生效" in item or "effective from" in item)
        )
        valid = when >= boundary if start else when <= boundary
        check(abs((when - boundary).days) <= 1, item)
        if valid:
            matches.append(item)
        else:
            other.append(number(item))
    if not matches:
        return answer(stale=tuple(other))
    check(len(matches) == 1 and query in matches[0], query)
    note = matches[0]
    limit = clause(note)
    if "effective from" in limit:
        limit = "effective from" + limit.split("effective from")[1]
    return answer(number(note), limit=(limit,), stale=tuple(other))


def infer(case: CaseSpec, side: SideSpec, request: dict[str, Any]) -> ProbeGold:
    """读每个请求，逐项提取适用证据并排除无权、越界或过期材料。"""
    fam = case.family
    docs = [str(a["messages"][0]["content"]) for a in side.adds]
    n = int(case.case_id[2:])
    q = request["query"]
    rev = request.get("known_at_revision")
    for i, entry in enumerate(side.adds):
        check(len(entry["messages"]) == 1 and entry["messages"][0]["role"] == "user", case.case_id)
        expected = int(fam == "separate_ledgers" and i == 1)
        check(sum(entry[k] != request[k] for k in ("user_id", "repo")) == expected, case.case_id)
    if fam in {"notebook_editions", "correction_letter"}:
        nums = list(map(number, docs))
        chosen = nums[0] if rev or len(nums) < 3 else nums[-1]
        if fam == "notebook_editions":
            if rev:
                chosen = nums[rev - 1]
            return answer(chosen, stale=tuple(v for v in nums if v != chosen), history=bool(rev))
        return answer(
            chosen,
            stale=tuple(v for v in nums[::2] if v != chosen),
            scope=(nums[1],),
            history=bool(rev),
        )
    if fam in {"chair_mandate", "ballot_transfer"}:
        first, a, second, b = [s.replace("_", " ") for s in VOTES[n - 21].split()]
        for writer, value in [(first, a), (second, b)]:
            check(any(writer in text and value in text for text in docs[-2:]), case.case_id)
        mandate = clause(docs[-3])
        if fam == "chair_mandate":
            check((first in mandate) != (second in mandate), case.case_id)
        else:
            check(first in docs[0] and first in mandate, case.case_id)
        return answer(
            mandate, b if second in mandate else a, scope=(a if second in mandate else b,)
        )
    if "valid_at" in request:
        return dated(docs, request["valid_at"], fam)
    if fam == "adjacent_contracts":
        group = re.split("给| for ", q)[1].split("定的")[0].split(".")[0]
        valid = [d for d in docs if group in clause(d)]
        check(len(valid) == 1, case.case_id)

        def choice(text: str) -> str:
            """取出指定组的选择。"""
            return re.split("定为| chose ", text)[1].split("，")[0].split(" as ")[0]

        return answer(
            choice(valid[0]),
            limit=(clause(valid[0]),),
            scope=(choice(next(d for d in docs if d not in valid)),),
        )
    if fam == "full_notice":
        body = re.split('[“"]', docs[0])[1].rstrip("。” .")
        statement, limits = re.split("。|[.] ", body)
        return answer(statement, limit=tuple(re.split("，|, ", limits)))
    if fam == "separate_ledgers":
        own, other = [
            re.split("敲定为|confirmed ", d)[1].split(" for ")[0].rstrip("。") for d in docs
        ]
        return answer(own, foreign=(other,))
    if fam == "unsigned_resolution":
        signer, draft, final = [s.replace("_", " ") for s in SIGNED[n - 101].split()]
        check(signer in docs[0] and draft in docs[1], case.case_id)
        if len(docs) < 3:
            return answer(scope=(draft,))
        check(signer in docs[2] and final in docs[2], case.case_id)
        return answer(clause(docs[0]), final, scope=(draft,))
    if fam == "withdrawal_elsewhere":
        current, other = [re.split("是| is ", d)[-1].rstrip("。.") for d in docs[:2]]
        return answer(current, scope=(other,))
    raise MemoryApiCaseError(fam)


def infer_pair(case: CaseSpec) -> tuple[CaseGold, str]:
    """先盲审单因素，再对两侧逐点独立判读。"""
    path = control(case)
    sides = [
        SideGold({p["probe_id"]: infer(case, side, p["request"]) for p in side.searches})
        for side in (case.left, case.right)
    ]
    return CaseGold(case.case_id, case.relation, sides[0], sides[1]), path
