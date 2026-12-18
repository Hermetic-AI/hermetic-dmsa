"""身份、签批、场地和复合收据题族的独立推断。"""

from __future__ import annotations

import re
from typing import Any

from helpers import (
    answer,
    handover_authority,
    need,
    signer_and_rule,
    text_of,
    value_after,
    value_for_entity,
)

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.gold_models import ProbeGold
from benchmarks.memory_api.spec import CaseSpec, SideSpec

JOINT_FIELDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "d091": (("摊位",), ("钥匙",)),
    "d092": (("课程",), ("材料",)),
    "d093": (("尾号",), ("司机",)),
    "d094": (("船名",), ("靠岸",)),
    "d095": (("分队",), ("计时",)),
    "d096": (("instrument",), ("tutor",)),
    "d097": (("booth",), ("key",)),
    "d098": (("room name",), ("breakfast",)),
    "d099": (("crop",), ("mentor",)),
    "d100": (("boat name",), ("boarding",)),
}


def _mixed_inboxes(side: SideSpec, request: dict[str, Any]) -> tuple[ProbeGold, list[str], str]:
    """按 Add 请求的 user_id 和 repo 定位唯一记录。"""
    user, repo = request["user_id"], request.get("repo")
    matches = [add for add in side.adds if add["user_id"] == user and add.get("repo") == repo]
    need(len(matches) == 1, "请求没有唯一匹配的本地收件箱")
    selected = str(matches[0]["messages"][0]["content"])
    foreign: list[str] = []
    other_repo: list[str] = []
    for add in side.adds:
        if add in matches:
            continue
        value = value_for_entity(str(add["messages"][0]["content"]))
        if add["user_id"] != user:
            foreign.append(value)
        elif add.get("repo") != repo:
            other_repo.append(value)
    return (
        answer(
            value_for_entity(selected),
            scoped=tuple(other_repo),
            foreign=tuple(foreign),
        ),
        [selected],
        "按 user_id 与 repo 区分本地、异用户、异仓库记录",
    )


def _countersignature(
    docs: list[str],
) -> tuple[ProbeGold, list[str], str]:
    """要求签署人和授权规则一致，否则按题面留空。"""
    rule, form = docs
    authorized, proposed, signer = signer_and_rule(rule, form)
    if authorized != signer:
        return (
            answer(scoped=(proposed, signer), empty=True),
            [],
            f"授权人 {authorized} 与实际签名 {signer} 不同",
        )
    return answer(rule, proposed, signer), [rule, form], "签字与授权规则一致"


def _handover(
    docs: list[str],
) -> tuple[ProbeGold, list[str], str]:
    """引用交接条款和新审批人签发内容，排除仅代收人。"""
    handover = docs[0]
    authorized = handover_authority(handover)
    selected = next(doc for doc in docs[1:] if authorized in doc)
    rejected = next(doc for doc in docs[1:] if doc != selected)
    rejected_value = value_after(rejected, ("选定", "selecting "))
    return (
        answer(handover, selected, scoped=(rejected_value,)),
        [handover, selected],
        f"新审批人是 {authorized}",
    )


def _sister_site(query: str, docs: list[str], cid: str) -> tuple[ProbeGold, list[str], str]:
    """精确定位目标分区，区别该分区撤销与相邻分区仍有效。"""
    aliases = (
        ("上街馆", "上街馆"),
        ("火车店", "火车店"),
        ("中厅", "中厅"),
        ("顺流", "顺流线"),
        ("青年队", "青年队"),
        ("upper field", "upper field"),
        ("riverside class", "riverside branch"),
        ("out front", "front room"),
        ("first bus", "first bus"),
        ("advanced class", "advanced class"),
    )
    requested = next((value for alias, value in aliases if alias in query), None)
    if requested is None:
        requested = next((value for _, value in aliases if value in query), None)
    if requested is None:
        requested = next((value for _, value in aliases if value in docs[0]), None)
    if requested is None:
        raise MemoryApiCaseError(cid)
    cancel = re.compile(r"撤销|取消|撤回|作废|withdrawn|dropped|canceled|scrap", re.IGNORECASE)
    relevant = [doc for doc in docs if requested in doc]
    canceled = any(requested in doc and cancel.search(doc) for doc in docs)
    active_elsewhere = tuple(
        value_for_entity(doc) for doc in docs if doc not in relevant and not cancel.search(doc)
    )
    if canceled:
        return answer(scoped=active_elsewhere, empty=True), [], f"目标分区 {requested} 已撤销"
    original = next(doc for doc in relevant if not cancel.search(doc))
    return (
        answer(value_for_entity(original), scoped=active_elsewhere),
        [original],
        f"目标分区为 {requested}",
    )


def _joint_receipt(cid: str, docs: list[str]) -> tuple[ProbeGold, list[str], str]:
    """查询必须同时具备的两项回执字段。"""
    required_fields = JOINT_FIELDS[cid]
    selected_docs: list[str] = []
    selected_values: list[str] = []
    missing: list[str] = []
    for markers in required_fields:
        doc = next(
            (item for item in docs if any(marker in item.casefold() for marker in markers)),
            None,
        )
        if doc is None:
            missing.append("|".join(markers))
            continue
        selected_docs.append(doc)
        value = value_for_entity(doc)
        selected_values.append(value)
    if missing:
        return (
            answer(scoped=tuple(selected_values), empty=True),
            [],
            f"缺少复合请求字段 {missing}",
        )
    need(len(selected_values) == 2, cid)
    return answer(*selected_values), selected_docs, "两项所需字段均在回执中"


def infer_scope(
    case: CaseSpec, side: SideSpec, request: dict[str, Any]
) -> tuple[ProbeGold, list[str], str] | None:
    """对身份、审批、范围撤销与联合字段题进行独立推断。"""
    docs = text_of(side)
    family = case.family
    if family == "mixed_inboxes":
        return _mixed_inboxes(side, request)
    if family == "countersignature":
        return _countersignature(docs)
    if family == "handover_desk":
        return _handover(docs)
    if family == "sister_site":
        return _sister_site(request["query"], docs, case.case_id)
    if family == "joint_receipt":
        return _joint_receipt(case.case_id, docs)
    return None
