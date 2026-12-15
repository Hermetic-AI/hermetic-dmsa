"""方向 04 集成样本：真实 Add/Search 链路逐字还原与固定窗口对照。

1. 临时库真实 Add 通知原文，Search 返回的证据包自带 message id 与
   chars=S:E 区间；包体正文必须与原文切片逐字一致，locate_span 用同一
   坐标系复现该区间，证明原文切片可逐字还原。
2. 同一预算下比较固定长度窗口与条件扩展是否同时覆盖金额、日期、
   适用主体与否定限制语（长文档样例，预算远小于全文）。
3. 跨用户隔离：bob 检索不到 alice 的原文。
"""

import re

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.ids import message_id, scope_key
from dmsa.memory.kernel.source_span import (
    SpanAnchor,
    digest_text,
    locate_span,
)

NOTICE = (
    "关于调整差旅住宿标准的通知\n"
    "\n"
    "一、国内标准\n"
    "第一条　国内员工出差住宿上限为 500 元，自四月一日起执行。\n"
    "第三条　北京四月住宿标准为 650 元，仅四月有效。\n"
    "试用期人员不适用。\n"
    "\n"
    "二、海外标准\n"
    "第四条　海外员工住宿标准为 650 元。\n"
    "五月起不再执行本通知。\n"
)

# 长文档样例：预算 110 远小于全文，固定窗口够不到小节标题与适用主体。
LONG_NOTICE = (
    "关于调整差旅住宿标准的通知\n"
    "\n"
    "一、国内标准\n"
    "第一条　国内员工出差住宿上限为 500 元，自四月一日起执行。\n"
    "第二条　机票按实际经济舱票价报销。\n"
    "第三条　北京市内交通凭票据实报销。\n"
    "第四条　北京四月住宿标准为 650 元，仅四月有效。\n"
    "试用期人员不适用。\n"
    "第五条　报销材料需在次月十日前提交。\n"
    "\n"
    "二、海外标准\n"
    "第六条　海外员工住宿标准为 650 元。\n"
    "五月起不再执行本通知。\n"
)

DOMESTIC_MARKERS = ("650 元", "四月", "国内", "不适用")


def _make_memory(tmp_path):
    memory = CodingMemory(tmp_path / "mem.db")
    revision = memory.add(
        "req-1", "alice", "s1",
        (SourceMessage("user", NOTICE),),
        repo="travel",
    )
    return memory, revision


def test_search_pack_span_locates_verbatim(tmp_path):
    """Search 证据包的 chars 区间与 locate_span 复现区间逐字一致。"""
    memory, revision = _make_memory(tmp_path)
    hits = memory.search("北京 四月 住宿 650 元", "alice", 5, repo="travel")
    assert hits, "检索必须命中已写入的通知"
    pack_head, pack_body = hits[0].content.split("\n", 1)
    match = re.search(r"message=([0-9a-f]+) chars=(\d+):(\d+)", pack_head)
    assert match, f"证据包头部缺少来源区间: {pack_head}"
    mid, start, end = match.group(1), int(match.group(2)), int(match.group(3))
    scope = scope_key("alice", "travel")
    assert mid == message_id(scope, "req-1", 0)
    # 现有读取能力给出的切片必须逐字来自原文
    assert pack_body == NOTICE[start:end]
    location = locate_span(
        NOTICE,
        source_id=mid,
        revision=revision,
        digest=digest_text(NOTICE),
        anchor=SpanAnchor(quote=pack_body),
        max_chars=len(NOTICE),
    )
    assert location.reason == "ok"
    assert (location.start, location.end) == (start, end)
    assert location.excerpt == pack_body


def test_conditional_span_stays_inside_stored_chunk(tmp_path):
    """条件扩展返回的区间落在既有 chunk 区间之内，坐标系一致。"""
    memory, revision = _make_memory(tmp_path)
    scope = scope_key("alice", "travel")
    rows = memory.store.db.execute(
        "SELECT start, end FROM chunks WHERE user_id=? AND message_id=?",
        (scope, message_id(scope, "req-1", 0)),
    ).fetchall()
    assert rows
    location = locate_span(
        NOTICE,
        source_id=message_id(scope, "req-1", 0),
        revision=revision,
        digest=digest_text(NOTICE),
        anchor=SpanAnchor(quote="北京四月住宿标准为 650 元", heading_hint="国内"),
        max_chars=110,
    )
    assert location.reason == "ok"
    assert location.complete
    for row in rows:
        if row["start"] <= location.start and location.end <= row["end"]:
            stored = memory.store.db.execute(
                "SELECT text FROM chunks WHERE user_id=? AND message_id=? AND start=? AND end=?",
                (scope, message_id(scope, "req-1", 0), row["start"], row["end"]),
            ).fetchone()
            assert stored["text"] == NOTICE[row["start"] : row["end"]]
            break
    else:
        raise AssertionError("定位区间没有落在任何已存储 chunk 内")


def test_conditional_expansion_beats_fixed_window():
    """同预算（115 字符）下：条件扩展覆盖金额+日期+主体+否定，固定窗口漏主体。"""
    digest = digest_text(LONG_NOTICE)
    conditional = locate_span(
        LONG_NOTICE,
        source_id="msg",
        revision=1,
        digest=digest,
        anchor=SpanAnchor(quote="北京四月住宿标准为 650 元", heading_hint="国内"),
        max_chars=115,
    )
    assert conditional.reason == "ok"
    assert conditional.complete
    assert LONG_NOTICE[conditional.start : conditional.end] == conditional.excerpt
    for marker in DOMESTIC_MARKERS:
        assert marker in conditional.excerpt, f"条件扩展漏掉必要限定: {marker}"
    assert len(conditional.excerpt) <= 115

    def fixed_window(text: str, quote: str, budget: int) -> str:
        """固定窗口基线：以命中点为中心的定长截取，任意字符粒度。"""
        pos = text.find(quote)
        left = max(0, pos - budget // 2)
        start = min(left, max(0, len(text) - budget))
        return text[start : start + budget]

    window = fixed_window(LONG_NOTICE, "650 元", 115)
    assert "650 元" in window  # 命中点本身必然可见
    missing = [m for m in DOMESTIC_MARKERS if m not in window]
    assert missing, "对照预算过宽，固定窗口未暴露缺口"
    assert "国内" in missing, "固定窗口应漏掉适用主体（小节标题）"


def test_cross_user_isolation(tmp_path):
    """跨用户：bob 检索不到 alice 写入的原文与来源 ID。"""
    memory, _revision = _make_memory(tmp_path)
    alice_mid = message_id(scope_key("alice", "travel"), "req-1", 0)
    hits = memory.search("北京 四月 住宿 650 元", "bob", 5, repo="travel")
    for hit in hits:
        assert alice_mid not in hit.content
        assert "650 元" not in hit.content
