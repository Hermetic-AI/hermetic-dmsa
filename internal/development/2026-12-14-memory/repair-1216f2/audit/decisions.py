"""F2 盲审。逐条读题后，按各组共有的证据用途记录原件序号。"""

from __future__ import annotations

import re
from datetime import date

from guard import require, texts
from transcribe import Choice

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.spec import CaseSpec


def valid_record(text: str, when: str, start: bool) -> Choice:
    """以包含边界当天的通知有效期为准。"""
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    require(len(dates) == 1, "通知须有唯一日期")
    boundary = date.fromisoformat(dates[0])
    requested = date.fromisoformat(when)
    if start and requested < boundary:
        return Choice(f"{when} 早于 {boundary}，通知尚未生效。")
    if not start and requested > boundary:
        return Choice(f"{when} 晚于 {boundary}，通知已过期。", stale=(1,))
    require(requested == boundary, "未覆盖有效期边界")
    edge = "生效首日" if start else "到期末日"
    return Choice(f"{when} 是{edge}，通知仍适用，须保留日期和条件。", (1,))


def select(case: CaseSpec, name: str, index: int) -> Choice:
    """逐侧选择证据，以本侧可见版本和请求身份为准。"""
    spec = case.left if name == "left" else case.right
    request = spec.searches[index]["request"]
    items = texts(spec)
    n = len(items)
    visible = request.get("known_at_revision", n)
    family = case.family
    if family == "last_revision":
        return Choice(
            f"只取截止第 {visible} 次写入时的末次更正，之前的值已被替换。",
            (visible,),
            tuple(range(1, visible)),
        )
    if family == "historical_gap":
        if visible == 1:
            return Choice("可见记录只有其他事项，查不到目标信息。")
        return Choice("第 2 条补录了目标信息，目前可见且无后续更正。", (2,))
    if family == "signed_decision":
        if n == 1:
            return Choice("仅有未签署的提案，缺签字文件。")
        return Choice("只有第 2 条有正式签字，草稿从未成为有效决定。", (2,))
    if family == "authority_handover":
        return Choice(
            "题目明示要原始授权、移交和继任人签字三件，前任事后建议无权生效。",
            (1, 2, 3),
            unauthorized=(4,),
        )
    if family == "neighbor_branch":
        if n == 3:
            return Choice("第 1 条被撤销。另一区及撤销通告均不提供本处现行安排。", stale=(1,))
        return Choice(
            "第 4 条恢复服务并确立新安排，取代原安排及其后停用状态。第 2 条属于邻区。",
            (4,),
            stale=(1, 3),
        )
    if family in ("personal_record", "repository_record"):
        ids = tuple(
            i
            for i, op in enumerate(spec.adds, 1)
            if op["user_id"] == request["user_id"] and op["repo"] == request["repo"]
        )
        scope = "用户" if family == "personal_record" else "仓库"
        outcome = "保留本人的本仓记录。" if ids else "无匹配记录，须留空。"
        return Choice(f"排除其他{scope}的原件。{outcome}", ids)
    if family in ("effective_start", "last_valid_day"):
        return valid_record(items[0], request["valid_at"], family == "effective_start")
    if family == "paired_notice":
        return Choice("主通知与补充通知均必需，预算容纳两条，各自的限制须保留。", (1, 2))
    if family == "two_record_answer":
        if n == 1:
            return Choice("只知第一件，缺第二件，按题意须整体留空。")
        return Choice("两条各自提供一个所需事项，共同构成完整凭据。", (1, 2))
    if family == "authorized_choice":
        return Choice(
            "第 1 条确认唯一决定人，第 2 条为本人签署，任何无权提议都不能改变决定。",
            (1, 2),
            unauthorized=(3,) if n > 2 else (),
        )
    raise MemoryApiCaseError(f"未审题族 {family}")
