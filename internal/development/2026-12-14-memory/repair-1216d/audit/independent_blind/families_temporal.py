"""草稿版本、历史栏位及日期题族的独立推断。"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from helpers import answer, choice_from_edit, need, quote, text_of, value_after

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.gold_models import ProbeGold
from benchmarks.memory_api.spec import CaseSpec, SideSpec


def infer_temporal(
    case: CaseSpec, side: SideSpec, request: dict[str, Any]
) -> tuple[ProbeGold, list[str], str] | None:
    """对历史修订、日历有效期与完整公告逐题判读。"""
    family = case.family
    docs = text_of(side)
    revision = request.get("known_at_revision")
    cid = case.case_id

    if family == "second_draft":
        index = 1 if revision == 2 else len(docs) - 1
        chosen = choice_from_edit(docs[index])
        other = tuple(choice_from_edit(d) for i, d in enumerate(docs) if i != index)
        if revision:
            return answer(chosen, scoped=other, historical=True), [docs[index]], "指定修订号"
        return answer(chosen, stale=other), [docs[index]], "最新一笔"

    if family == "record_with_gap":
        if revision is None:
            chosen = docs[-1]
            old = value_after(docs[1], ("写的是", "with "))
            return (
                answer(value_after(chosen, ("更新为", "reads ")), stale=(old,)),
                [chosen],
                "现行栏位",
            )
        index = int(revision) - 1
        if index == 0:
            return answer(historical=True, empty=True), [], "该修订只核对其他字段"
        chosen = docs[index]
        value = value_after(chosen, ("写的是", "with "))
        other = tuple(
            value_after(d, ("更新为", "写的是", "reads ", "with "))
            for i, d in enumerate(docs[1:], start=1)
            if i != index
        )
        return answer(value, scoped=other, historical=True), [chosen], "指定修订有记录"

    if family == "bulletin_and_rider":
        texts = [quote(doc) for doc in docs]
        need(request["top_k"] >= len(texts) == 2, cid)
        return answer(*texts), docs, "完整摘录正文与附则"

    if family == "expiry_wording":
        date_match = re.search(r"\d{4}-\d{2}-\d{2}", docs[0])
        if date_match is None:
            raise MemoryApiCaseError(cid)
        cutoff = date_match[0]
        exclusive = "不含当日" in docs[0] or "exclusive" in docs[0]
        when = date.fromisoformat(request["valid_at"])
        boundary = date.fromisoformat(cutoff)
        valid = when < boundary if exclusive else when <= boundary
        if not valid:
            return (
                answer(empty=True),
                [],
                f"查询日 {when.isoformat()} 超过有效截止边界 {cutoff}",
            )
        if " ends on " in docs[0]:
            clause = "ends on " + docs[0].split(" ends on ", 1)[1].rstrip(".")
            value = docs[0].split(" is ", 1)[1].split(". It ends", 1)[0]
        else:
            clause = docs[0].split("，")[-1].rstrip("。")
            value_match = re.search(r"为(.+?)，", docs[0])
            if value_match is None:
                raise MemoryApiCaseError(cid)
            value = value_match[1]
        return (
            answer(value, limits=(clause,)),
            [docs[0]],
            (f"查询日 {when.isoformat()} 落在有效期间，排他截止日 {cutoff}"),
        )

    if family == "single_day_exception":
        dates = re.findall(r"\d{4}-\d{2}-\d{2}", " ".join(docs))
        need(bool(dates), cid)
        exception = dates[0]
        temporary = next(doc for doc in docs if "仅" in doc or "only on" in doc)
        regular = next(doc for doc in docs if doc != temporary)
        selected = temporary if request["valid_at"] == exception else regular
        value = value_after(selected, ("为", "是", " is ")).split("，", 1)[0]
        value = value.split(", except ", 1)[0].split(" only on ", 1)[0]
        other_document = regular if selected == temporary else temporary
        wrong = value_after(other_document, ("为", "是", " is ")).split("，", 1)[0]
        wrong = wrong.split(", except ", 1)[0].split(" only on ", 1)[0]
        return (
            answer(value, scoped=(wrong,), limits=(exception,)),
            [selected],
            (f"查询日与例外日 {exception} 对照"),
        )

    if family == "archived_memo":
        revision = request.get("known_at_revision")
        index = int(revision) - 1 if revision else len(docs) - 1
        if index < 0 or index >= len(docs):
            return answer(historical=True, empty=True), [], "请求修订在记录中不存在"
        source = docs[index]
        content = quote(source)
        sentences = tuple(
            part.strip() for part in re.split(r"(?<=[。.!?])\s*", content) if part.strip()
        )
        need(len(sentences) == 2, cid)
        return (
            answer(*sentences, historical=bool(revision)),
            [source],
            ("指定首版的历史正文" if revision else "现行正文"),
        )

    return None
