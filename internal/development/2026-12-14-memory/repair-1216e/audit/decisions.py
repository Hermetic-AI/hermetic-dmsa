"""E 批逐题阅读后的独立原件选择，按同一题族中实际重复的判断规则归纳。"""

from __future__ import annotations

import re
from datetime import date

from guard import require, texts
from transcribe import Choice

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.spec import CaseSpec


def dated_choice(text: str, valid_at: str) -> Choice:
    """逐条比较通知里的首末日期，含边界日。"""
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    require(len(dates) == 1, "生效或失效日期不唯一")
    day, boundary = date.fromisoformat(valid_at), date.fromisoformat(dates[0])
    if "起生效" in text or "effective from" in text:
        if day < boundary:
            return Choice(f"查询日 {day} 早于生效日 {boundary}，未生效材料归其他。")
        return Choice(f"自 {boundary} 起有效，含生效当日。", (1,))
    require("有效至" in text or "valid through" in text, "未识别截止条款")
    if day > boundary:
        return Choice(f"查询日 {day} 已超过截止日 {boundary}，旧通知过期。", stale=(1,))
    return Choice(f"通知截至 {boundary} 当天结束，查询仍在有效期内。", (1,))


def withdrawal(records: tuple[str, ...], query: str) -> Choice:
    """从题目确定目标分区，逐一检查撤回通知具体指向。"""
    first, second, notice = records
    if "撤销" in notice:
        branch = notice.split("撤销")[0]
        target = first.startswith(branch)
        require(target != second.startswith(branch), "撤销对象不唯一")
    else:
        branch = notice.rsplit(" for ", 1)[1].rstrip(".")
        target = f" for {branch} is " in first
        require(target != (f" for {branch} is " in second), "撤回分区不唯一")
    require((branch in query) == target, "撤销对象与问题指向冲突")
    if target:
        return Choice(
            f"{branch} 的原安排已撤回。问题只收有效安排，撤回通知和相邻分区均不交付。",
            stale=(1,),
        )
    return Choice(f"撤销对象为相邻分区 {branch}，目标原件仍有效。", (1,))


def select(case: CaseSpec, side_name: str, index: int) -> Choice:
    """按本侧问题、原件、身份和时间独立求解，关系字段只供事后复核。"""
    side = case.left if side_name == "left" else case.right
    request = side.searches[index]["request"]
    records = texts(side)
    cutoff = request.get("known_at_revision", len(records))
    query = request["query"]
    require(1 <= cutoff <= len(records), "本批次出现非预期版本数")
    family = case.family
    if family == "corrected_copy":
        if "known_at_revision" in request:
            require(f"第{cutoff}次" in query or f"revision {cutoff}" in query, "问题版本不符")
        return Choice(
            f"可见写入止于第 {cutoff} 条，连续更正只取该时点最后一条。"
            "更早记录被替换，之后写入的内容尚不可见。",
            (cutoff,),
            tuple(range(1, cutoff)),
        )
    if family == "blank_archive":
        require("不涉及" in records[0] or "excluding" in records[0], "首条的事项不清楚")
        if cutoff == 1:
            return Choice("首条明确排除所问事项。登记尚未写入，缺证留空。")
        return Choice("第二条首次正式登记所问事项。第一条属于另一事项。", (2,))
    if family == "draft_signature":
        require("没签字" in records[0] or records[0].startswith("Unsigned"), "首条状态异常")
        if len(records) == 1:
            return Choice("只有未签草案，缺少正式签字。")
        require("正式签字" in records[1] or records[1].startswith("Signed"), "缺少正式签字")
        return Choice("第二条为正式签字件。首条草案从未生效，归其他。", (2,))
    if family == "transfer_chain":
        require("最初" in records[0] or "originally" in records[0], "原授权条件缺失")
        require("卸任后" in records[4] or "After leaving office" in records[4], "权限不清楚")
        return Choice(
            "问题明示要求原授权、移交、新任签署。任内旧决定被替换，离任后的提议无权。",
            (1, 3, 4),
            (2,),
            (5,),
        )
    if family == "namesake_branches":
        return withdrawal(records, query)
    if family in ("personal_record", "parallel_books"):
        ids = tuple(
            i
            for i, op in enumerate(side.adds, 1)
            if (op["user_id"], op["repo"]) == (request["user_id"], request["repo"])
        )
        require(len(ids) == 1, "本账册有效记录不唯一")
        return Choice("仅同一用户且同一账册的选择有效。不同用户或仓库的记录无权交付。", ids)
    if family in ("effective_date", "expiry_date"):
        return dated_choice(records[0], request["valid_at"])
    if family == "notice_and_exception":
        require(all(re.search("[；;]", record) for record in records), "未提供独立限制")
        return Choice("同时要求公告和补充条款，两条各带必要限制。", (1, 2))
    if family == "joint_evidence":
        if len(records) == 1:
            return Choice("只具备一项确认，问题要求同时交付两项，残件留空。")
        return Choice("两项确认均已提供，分别作为必要原件。", (1, 2))
    if family == "unauthorized_objection":
        signer = (
            records[0].split("只授权")[1].split("一人")[0]
            if "只授权" in records[0]
            else records[0].split()[1]
        )
        require(records[1].startswith(signer), "签字人非被授权人")
        if len(records) > 2:
            require(not records[2].startswith(signer), "异议人为有权人")
            return Choice(
                f"仅 {signer} 有决定权。附授权和其签字，第三条异议人无权。", (1, 2), (), (3,)
            )
        return Choice(f"仅 {signer} 有决定权。附授权和其签字。", (1, 2))
    raise MemoryApiCaseError(f"未阅读的题族 {family}")
