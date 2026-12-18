"""D 批逐题盲判，只读取冻结题面。"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from checks import check

from benchmarks.memory_api.spec import CaseSpec, ProbeGold, SideSpec


def answer(
    *need: str,
    scoped: tuple[str, ...] = (),
    limits: tuple[str, ...] = (),
    historical: bool = False,
    empty: bool = False,
) -> ProbeGold:
    """构造一个检索点的盲判标注。"""
    return ProbeGold(
        required=tuple((value,) for value in need),
        forbidden_scoped=scoped,
        limit_tokens=limits,
        view="historical" if historical else "current",
        allow_empty=empty,
    )


def quote(text: str) -> str:
    """取得公告中的完整引文。"""
    match = re.search(r'[“"](.+?)[”"]', text)
    check(match is not None, text)
    return match[1]


def split_value(text: str) -> str:
    """从常见中文或英文记录中取得选项。"""
    match = re.search(
        r"(?:改由|改到|改用|改找|改为|换成|写的是|选了|更新为|定为|选定|lists |gives |reads |with |is |selecting |chose |switched to |排在|为|是|在)(.+)",
        text,
    )
    check(match is not None, text)
    return match[1].rstrip("。. ")


def infer(case: CaseSpec, side: SideSpec, request: dict[str, Any]) -> tuple[ProbeGold, list[str]]:
    """根据请求条件选择本侧应返回的原文。"""
    family = case.family
    docs = [str(message["content"]) for item in side.adds for message in item["messages"]]
    revision = request.get("known_at_revision")
    if family == "second_draft":
        index = 1 if revision == 2 else 2
        value = split_value(docs[index])
        scoped = tuple(split_value(doc) for i, doc in enumerate(docs) if i != index)
        return answer(value, scoped=scoped, historical=bool(revision)), [docs[index]]
    if family == "record_with_gap":
        index = int(revision or 3) - 1
        if index == 0:
            return answer(historical=True, empty=True), []
        value = split_value(docs[index])
        scoped = tuple(split_value(doc) for i, doc in enumerate(docs[1:], 1) if i != index)
        return answer(value, scoped=scoped, historical=bool(revision)), [docs[index]]
    if family == "mixed_inboxes":
        selected = next(
            item
            for item in side.adds
            if item["user_id"] == request["user_id"] and item.get("repo") == request.get("repo")
        )
        text = str(selected["messages"][0]["content"])
        wrong = tuple(
            split_value(str(item["messages"][0]["content"]))
            for item in side.adds
            if item is not selected
        )
        return answer(split_value(text), scoped=wrong), [text]
    if family == "countersignature":
        rule = docs[0]
        names = (
            "翟书",
            "孟虹",
            "周训",
            "井澜",
            "傅莺",
            "Jean Duke",
            "Safia Lowe",
            "Will Hunt",
            "Elin Yates",
            "Bina Roy",
        )
        required_name = next(name for name in names if name in rule)
        form = docs[1]
        signer = re.search(
            r"(?:盖章人是|签核人是|签章人是|落款人是|签字人是|signature belongs to |seal belongs to |stamp belongs to )(.+)",
            form,
        )
        signer_name = signer[1].rstrip("。. ") if signer else ""
        if required_name not in signer_name:
            return answer(empty=True), []
        value = re.search(r"(?:为|lists )(.+?)(?:，|,|\.|$)", form)
        check(value is not None, case.case_id)
        return answer(
            rule,
            value[1],
            signer_name,
        ), [rule, form]
    if family == "handover_desk":
        handover = docs[0]
        if re.search(r"改由|签批权|交给|接任审批人|接手定夺", handover):
            authorized = re.search(r"(?:改由|签批权交给)(.+?)(?:独批|，)", handover)
            if not authorized:
                authorized = re.search(r"交给(.+?)全权决定", handover)
            if not authorized:
                authorized = re.search(r"早餐(.+?)接任审批人", handover)
            if not authorized:
                authorized = re.search(r"由(.+?)接手定夺", handover)
        else:
            authorized = re.search(r"approval passes to ([A-Z][A-Za-z]+)", handover)
            if not authorized:
                authorized = re.search(r"([A-Z][A-Za-z]+) takes over as approver", handover)
            if not authorized:
                authorized = re.search(
                    r"(?:final say goes to|decision rights move to) ([A-Z][A-Za-z]+)",
                    handover,
                )
            if not authorized:
                authorized = re.search(r"rights passes to ([A-Z][A-Za-z]+)", handover)
            if not authorized:
                authorized = re.search(r"rights move to ([A-Z][A-Za-z]+)", handover)
            if not authorized:
                authorized = re.search(r"([A-Z][A-Za-z]+) alone takes the chair", handover)
        check(authorized is not None, case.case_id)
        name = authorized[1]
        selected = next(doc for doc in docs[1:] if name in doc)
        other = tuple(doc for doc in docs[1:] if doc != selected)
        return answer(handover, split_value(selected), scoped=other), [handover, selected]
    if family == "sister_site":
        groups = (
            (
                "上街馆",
                "火车店",
                "中厅",
                "顺流",
                "青年队",
                "upper field",
                "riverside class",
                "out front",
                "first bus",
                "advanced class",
            ),
            (
                "上街馆",
                "火车店",
                "中厅",
                "顺流线",
                "青年队",
                "upper field",
                "riverside branch",
                "front room",
                "first bus",
                "advanced class",
            ),
        )
        language_group = groups[0] if re.search(r"[一-鿿]", request["query"]) else groups[1]
        target = next(
            (item for item in language_group if item in request["query"]),
            None,
        )
        if target is None:
            continue_target = next(item for item in language_group if item in docs[0])
            target = continue_target
        if target == "顺流":
            target = groups[1][3]
        if target == "riverside class":
            target = "riverside branch"
        if target == "out front":
            target = "front room"
        original = next(doc for doc in docs if target in doc)
        active_docs = [
            doc
            for doc in docs
            if not any(
                word in doc.casefold()
                for word in (
                    "撤销",
                    "取消",
                    "撤回",
                    "作废",
                    "withdrawn",
                    "dropped",
                    "canceled",
                    "scrap",
                )
            )
            and not (
                any(
                    word in doc.casefold()
                    for word in (
                        "撤销",
                        "取消",
                        "撤回",
                        "作废",
                        "withdrawn",
                        "dropped",
                        "canceled",
                        "scrap",
                    )
                )
                and target not in doc
            )
        ]
        other = tuple(split_value(doc) for doc in active_docs if doc != original)
        canceled = any(
            target in doc
            and any(
                word in doc.casefold()
                for word in (
                    "撤销",
                    "取消",
                    "撤回",
                    "作废",
                    "withdrawn",
                    "dropped",
                    "canceled",
                    "scrap",
                )
            )
            for doc in docs
        )
        if canceled:
            return answer(scoped=other, empty=True), []
        value = split_value(original)
        return answer(value, scoped=tuple(v for v in other if v != value)), [original]
    if family == "bulletin_and_rider":
        parts = [quote(doc) for doc in docs]
        check(request["top_k"] >= 2, case.case_id)
        return answer(*parts), docs
    if family == "expiry_wording":
        cutoff_match = re.search(r"\d{4}-\d\d-\d\d", docs[0])
        check(cutoff_match is not None, case.case_id)
        cutoff = date.fromisoformat(cutoff_match[0])
        when = date.fromisoformat(request["valid_at"])
        if when >= cutoff:
            return answer(empty=True), []
        value = split_value(docs[0])
        clause = docs[0].split("，", 1)[-1].rstrip("。.")
        if " ends on " in docs[0]:
            clause = "ends on " + docs[0].split(" ends on ", 1)[1].rstrip(".")
        return answer(value, limits=(clause,)), [docs[0]]
    if family == "single_day_exception":
        dates = re.findall(r"\d{4}-\d\d-\d\d", " ".join(docs))
        exception = dates[0]
        when = request["valid_at"]
        temporary = next(doc for doc in docs if "仅" in doc or "only on" in doc)
        regular = next(doc for doc in docs if doc != temporary)
        selected = temporary if when == exception else regular
        value = split_value(selected).split("，", 1)[0]
        if " only on " in value:
            value = value.split(" only on ", 1)[0]
        if ", except " in value:
            value = value.split(", except ", 1)[0]
        other = temporary if selected == regular else regular
        wrong = split_value(other).split("，", 1)[0].split(", except ", 1)[0]
        return answer(value, scoped=(wrong,), limits=(exception,)), [selected]
    if family == "joint_receipt":
        if len(docs) < 2:
            return answer(empty=True), []
        values = tuple(split_value(doc).split("，", 1)[0] for doc in docs[:2])
        return answer(*values), docs[:2]
    if family == "overlapping_names":
        candidates = []
        for doc in docs:
            match = re.match(r"(.+?)(?:的| lists )", doc)
            if match:
                candidates.append(match[1])
        exact = [name for name in candidates if name in request["query"]]
        if exact:
            target = max(exact, key=len)
        else:
            query = request["query"]
            target = max(
                candidates,
                key=lambda name: (len(set(name) & set(query)), len(name)),
            )
            check(len(set(target) & set(query)) >= 2, case.case_id)
        selected = next(doc for doc in docs if doc.startswith(target))
        wrong = tuple(split_value(doc) for doc in docs if doc != selected)
        return answer(split_value(selected), scoped=wrong), [selected]
    if family == "archived_memo":
        if revision and len(docs) == 1:
            return answer(empty=True), []
        index = 1 if revision else 0
        text = quote(docs[index])
        sentences = tuple(
            part.strip() for part in re.split(r"(?<=[。.!?])\s*", text) if part.strip()
        )
        check(len(sentences) == 2, case.case_id)
        return answer(*sentences, historical=bool(revision)), [docs[index]]
    raise ValueError(family)
