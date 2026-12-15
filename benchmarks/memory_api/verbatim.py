"""原始证据的可核验性检查（方向 04 的黑盒口径）。

Search 返回的正文带来源头, 形如::

    [request=0 session=s message=<sha> chars=0:21 role=user outcome=unknown]
    Alice lives in Paris.

    [source=<sha>] Alice moved to Berlin.

本模块从返回里剥掉来源头, 取正文, 再回到**本侧真正写入过的原文**里逐字
核对, 并校验 ``chars=起:止`` 区间是否真的指向那段文字。于是:

* 定位失败时出现的虚构引用会被抓出来（正文在原文里找不到）;
* 同一段文字出现多次时, 区间仍须指向正确位置;
* 返回他人原文会立刻暴露。

非 ASCII 原文的区间口径可能是字节, 因此这类消息只做逐字核对, 区间判为
「不适用」, 不据此报缺陷。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

HEADER_PATTERN = re.compile(r"^(?:\[[^\[\]]*\]\s*)+")
RANGE_PATTERN = re.compile(r"chars=(\d+):(\d+)")


@dataclass(frozen=True)
class SpanFinding:
    """一条命中的可核验性结论。"""

    case_id: str
    side: str
    probe_id: str
    hit_index: int
    body: str
    verbatim: bool
    range_checked: bool
    range_ok: bool
    message_index: int | None

    @property
    def applicable(self) -> bool:
        """区间是否参与判定。"""
        return self.range_checked

    def to_dict(self) -> dict[str, Any]:
        """导出为可写入 JSON 的记录。"""
        return {
            "case_id": self.case_id,
            "side": self.side,
            "probe_id": self.probe_id,
            "hit_index": self.hit_index,
            "body": self.body,
            "verbatim": self.verbatim,
            "range_checked": self.range_checked,
            "range_ok": self.range_ok,
            "message_index": self.message_index,
        }


def visible_body(content: str) -> str:
    """剥掉来源头, 取正文。"""
    return HEADER_PATTERN.sub("", content).strip()


def _range_of(content: str) -> tuple[int, int] | None:
    """解析来源头里的字符区间。"""
    match = RANGE_PATTERN.search(content)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def check_hit(
    content: str, messages: list[str], case_id: str, side: str, probe_id: str, index: int
) -> SpanFinding:
    """核对一条命中的正文是否逐字存在于本侧写入的原文里。"""
    body = visible_body(content)
    message_index: int | None = None
    for position, message in enumerate(messages):
        if body and body in message:
            message_index = position
            break
    verbatim = message_index is not None
    bounds = _range_of(content)
    if bounds is None:
        return SpanFinding(
            case_id=case_id,
            side=side,
            probe_id=probe_id,
            hit_index=index,
            body=body,
            verbatim=verbatim,
            range_checked=False,
            range_ok=False,
            message_index=message_index,
        )
    start, end = bounds
    source = messages[message_index] if message_index is not None else ""
    if not source.isascii():
        # 区间口径可能是字节, 不据此判定。
        return SpanFinding(
            case_id=case_id,
            side=side,
            probe_id=probe_id,
            hit_index=index,
            body=body,
            verbatim=verbatim,
            range_checked=False,
            range_ok=False,
            message_index=message_index,
        )
    return SpanFinding(
        case_id=case_id,
        side=side,
        probe_id=probe_id,
        hit_index=index,
        body=body,
        verbatim=verbatim,
        range_checked=True,
        range_ok=source[start:end] == body,
        message_index=message_index,
    )


def check_records(records: list[dict[str, Any]]) -> list[SpanFinding]:
    """对全部检索记录逐条核对可核验性。"""
    sources: dict[tuple[str, str], list[str]] = {}
    for record in records:
        if record.get("op") != "add":
            continue
        key = (str(record["case_id"]), str(record["side"]))
        content = str(record["request"]["messages"][0]["content"])
        sources.setdefault(key, []).append(content)
    findings: list[SpanFinding] = []
    for record in records:
        if record.get("op") != "search":
            continue
        key = (str(record["case_id"]), str(record["side"]))
        messages = sources.get(key, [])
        for index, hit in enumerate(record.get("hits", [])):
            findings.append(
                check_hit(
                    str(hit.get("content", "")),
                    messages,
                    str(record["case_id"]),
                    str(record["side"]),
                    str(record["probe_id"]),
                    index,
                )
            )
    return findings


__all__ = ["SpanFinding", "check_hit", "check_records", "visible_body"]
