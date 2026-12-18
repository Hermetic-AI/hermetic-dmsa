"""原件交付措辞与增录消息构造。"""

from typing import Any

ZH_SUFFIXES = (
    "请把必要原件逐条全文照录，限制和句尾标点都保留。缺少任何依据时留空。",
    "我要核对原件。逐条抄全每条必要消息，限制及最后标点不能省。材料不齐就不回复。",
    "若证据齐全，请逐条给原文全文，保留条件和末尾标点，否则不作答。",
    "别概括，把所需每条消息完整照抄到最后一个符号，附带限制都要。任何一条缺失就不返回内容。",
    "为了归档，每条必要原文都要逐字抄到句末标点，限制也要带上。证据不齐则空。",
    "请将必要记录按原样复制，含限制和句末标点。无法确认所有条目时请留白。",
    "请核账，逐条复制所需全文，保留限制及末尾标点。缺一条时留空。",
    "归档需要每条依据的完整原句。请勿删限制或句末标点，证据不足就提交空结果。",
)
EN_SUFFIXES = (
    "Quote each required source in full, preserving every restriction "
    "and closing mark. Return nothing if any source is missing.",
    "I need to check the original. Copy every required message verbatim "
    "through its final punctuation, including conditions. Leave blank if incomplete.",
    "If all evidence is present, reproduce the full source sentences "
    "exactly, limits and final punctuation included. Otherwise do not answer.",
    "For the file, paste every necessary message word for word from start to finish, "
    "keeping its restrictions and final punctuation. Return nothing if one is missing.",
    "For an audit, include complete verbatim text for each required record, "
    "including all limits and final punctuation. Leave empty without complete evidence.",
    "Send the whole required message exactly as written. Keep the "
    "conditions and final mark, and stay silent if evidence is incomplete.",
    "After applying the requested scope, quote the complete original wording "
    "including restrictions and end punctuation. Return nothing if incomplete.",
    "I need the complete original text of every required item, "
    "no paraphrase, with limits and final mark. Return blank if incomplete.",
)


def msg(text: str) -> dict[str, Any]:
    """构造单条用户消息。"""
    return {"role": "user", "content": text}


def add(
    cid: str,
    position: int,
    text: str,
    user: str,
    repo: str,
    *,
    foreign_user: bool = False,
    foreign_repo: bool = False,
) -> dict[str, Any]:
    """写入独立作用域。"""
    if foreign_user:
        user = f"other-{cid}"
    if foreign_repo:
        repo = f"archive-{cid}"
    return {
        "request_id": f"{cid}-r{position}",
        "user_id": user,
        "session_id": f"{cid}-s{position}",
        "repo": repo,
        "messages": [msg(text)],
    }
