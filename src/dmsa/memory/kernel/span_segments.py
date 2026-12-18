"""把已授权原文切成句子、标题与代码符号的确定性分段。

供 :mod:`dmsa.memory.kernel.source_span` 消费：所有区间一律是原始 Python
字符串的左闭右开字符偏移，不引入 UTF-8 字节、行号或归一化文本坐标；
行号只在代码符号区间上作为附加元数据返回，从不参与切片。
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from dmsa.errors import MemoryLayerError
from dmsa.memory.kernel.span_boundaries import (
    ends_sentence,
    extra_condition,
    has_sentence_end,
    independent_rate,
)


class SpanSegmentError(MemoryLayerError):
    """原文分段输入非法（类型错误或不可编码的 Unicode）。"""


SENTENCE = "sentence"
HEADING = "heading"

# 行首标题：第X章/编/部分、一、/1./2.3./（1）/markdown 标题；命中且整行
# 较短才认定。第X条/款/项是条款句本身，不作为小节标题，避免把目标句
# 当成标题而丢掉句子切分。
_HEADING_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百千0-9０-９]+[章编部分]"
    r"|[一二三四五六七八九十]+\s*[、.]"
    r"|\d{1,3}(?:\.\d{1,3}){0,3}\s*[、.．)）]"
    r"|表\s*[0-9０-９]+(?!.*[。！？；])|#{1,6}\s)"
)
_MAX_HEADING_CHARS = 60
_MAX_TITLE_CHARS = 40
_LINE_SPLIT = re.compile(r"[^\r\n\u2028\u2029\u0085\u000b\u000c]+")

# 否定与例外：裁掉任何一处都可能反转含义。
NEGATION_WORDS: tuple[str, ...] = (
    "不适用",
    "不予",
    "不得",
    "不再",
    "不包括",
    "不含",
    "不能",
    "未通过",
    "除外",
    "例外",
    "禁止",
    "仅限",
    "限于",
    "除非",
    "另行",
    "需经",
    "废止",
    "失效",
    "取消",
    "撤销",
    "仅",
)
# 生效日期与施行时间。
DATE_RE = re.compile(
    r"\d{1,4}\s*年|[一二三四五六七八九十\d]{1,3}\s*月|\d{1,2}\s*日|\d{4}[-/]\d{1,2}"
    r"|自[^。！？;；]{0,10}起|生效|施行|实施|起执行|截止|有效期"
)
# 适用主体与范围。
SUBJECT_WORDS: tuple[str, ...] = (
    "适用",
    "范围",
    "对象",
    "面向",
    "针对",
    "本通知",
    "本规定",
    "本标准",
    "本办法",
    "本细则",
    "本文件",
    "人员",
    "员工",
    "单位",
    "地区",
    "国内",
    "海外",
    "境外",
    "各省",
    "分公司",
    "分部",
)


@dataclass(frozen=True)
class Segment:
    """原文中的一个标题或句子分段（原始字符偏移）。

    ``section`` 是所属小节编号：标题自身的编号即小节编号，首个标题之前
    的内容为 -1。
    """

    kind: str
    start: int
    end: int
    text: str
    section: int


@dataclass(frozen=True)
class SymbolSpan:
    """Python 原文中一个符号定义的字符区间与行段。"""

    start: int
    end: int
    name: str
    first_line: int
    last_line: int


def qualifier_flags(text: str) -> tuple[bool, bool, bool]:
    """返回（否定或例外、日期或生效、主体或范围）三个布尔标记。"""
    return (
        any(word in text for word in NEGATION_WORDS) or extra_condition(text),
        DATE_RE.search(text) is not None,
        any(word in text for word in SUBJECT_WORDS),
    )


def _trim(text: str, start: int, end: int) -> tuple[int, int] | None:
    """把 [start, end) 收缩到非空白字符的实际范围；全空白返回 None。"""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return None if start == end else (start, end)


def _sentence_spans(text: str, line_start: int) -> list[tuple[int, int]]:
    """在一行内按句末标点切分，返回原始偏移的句子区间（就近并入标点）。

    句界判定见 :mod:`dmsa.memory.kernel.span_boundaries`: 中文标点之外,
    英文句号在「后面是空白或行尾、前面不是缩写或单字母」时也算句界。
    """
    spans: list[tuple[int, int]] = []
    seg_start: int | None = None
    for index, char in enumerate(text):
        if ends_sentence(text, index):
            if seg_start is not None:
                spans.append((seg_start, line_start + index + 1))
                seg_start = None
        elif seg_start is None and not char.isspace():
            seg_start = line_start + index
    if seg_start is not None:
        trimmed = _trim(text, seg_start - line_start, len(text))
        if trimmed is not None:
            spans.append((trimmed[0] + line_start, trimmed[1] + line_start))
    return spans


def segment_text(text: str) -> tuple[Segment, ...]:
    """把原文切成标题与句子分段，偏移为原始字符串字符坐标。

    空白行被跳过；文档第一个不含句末标点的短行视为标题，使标题前也能
    有所属小节。文本类型或 Unicode 可编码性非法时抛出
    :class:`SpanSegmentError`。
    """
    if not isinstance(text, str):
        raise SpanSegmentError("text must be a string")
    try:
        text.encode("utf-8")
    except UnicodeError as exc:
        raise SpanSegmentError("text must be valid Unicode") from exc
    segments: list[Segment] = []
    section = -1
    seen_heading = False
    for match in _LINE_SPLIT.finditer(text):
        line_start, _line_end = match.span()
        line = match.group()
        trimmed = _trim(line, 0, len(line))
        if trimmed is None:
            continue
        content = line[trimmed[0] : trimmed[1]]
        is_title = (
            not seen_heading
            and section < 0
            and len(content) <= _MAX_TITLE_CHARS
            and not has_sentence_end(content)
            and not independent_rate(content)
        )
        is_heading = is_title or (
            len(content) <= _MAX_HEADING_CHARS and _HEADING_RE.match(content) is not None
        )
        if is_heading:
            section += 1
            seen_heading = True
            segments.append(
                Segment(
                    HEADING,
                    line_start + trimmed[0],
                    line_start + trimmed[1],
                    content,
                    section,
                )
            )
        else:
            for start, end in _sentence_spans(line, line_start):
                segments.append(Segment(SENTENCE, start, end, text[start:end], section))
    return tuple(segments)


def section_bounds(segments: tuple[Segment, ...], text_len: int) -> dict[int, tuple[int, int]]:
    """返回每个小节的 [start, end) 字符范围；标题前的小节从 0 开始。"""
    bounds: dict[int, tuple[int, int]] = {}
    starts: list[tuple[int, int]] = []
    for seg in segments:
        if seg.kind == HEADING:
            starts.append((seg.section, seg.start))
    for index, (sec, start) in enumerate(starts):
        end = starts[index + 1][1] if index + 1 < len(starts) else text_len
        bounds[sec] = (start, end)
    if starts:
        bounds[-1] = (0, starts[0][1])
    else:
        bounds[-1] = (0, text_len)
    return bounds


def line_starts(text: str) -> list[int]:
    r"""返回每个物理行（1 起）的起始字符偏移；兼容 CRLF 与孤立 CR。

    与 Python 源码的行号口径一致：只把 ``\n``、``\r\n`` 与孤立 ``\r``
    视为换行，不含 Unicode 分隔符，保证与 :func:`ast.parse` 对齐。
    """
    starts = [0]
    index = 0
    total = len(text)
    while index < total:
        char = text[index]
        if char == "\n" or (char == "\r" and (index + 1 >= total or text[index + 1] != "\n")):
            starts.append(index + 1)
        index += 1
    return starts


def symbol_spans(text: str, symbol: str) -> tuple[SymbolSpan, ...]:
    """定位 Python 原文中符号定义的字符区间。

    ``symbol`` 支持 ``Class.method`` 精确限定；裸名命中多个作用域时全部
    返回，由调用方按歧义处理。文本无法解析为 Python 或符号不存在时返回
    空元组，不做任何模糊猜测。
    """
    name = symbol.strip()
    if not name:
        return ()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return ()
    starts = line_starts(text)

    def offset(line: int) -> int:
        return starts[line - 1] if 1 <= line <= len(starts) else len(text)

    def content_end(line: int) -> int:
        line_start = offset(line)
        end = starts[line] if line < len(starts) else len(text)
        while end > line_start and text[end - 1].isspace():
            end -= 1
        return end

    found: list[SymbolSpan] = []

    def walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified = f"{prefix}.{child.name}" if prefix else child.name
                first = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                last = child.end_lineno or child.lineno
                start = offset(first)
                while start < len(text) and text[start].isspace():
                    start += 1
                found.append(SymbolSpan(start, content_end(last), qualified, first, last))
                walk(child, qualified)
            else:
                walk(child, prefix)

    walk(tree, "")
    exact = [span for span in found if span.name == name]
    if exact:
        return tuple(exact)
    return tuple(span for span in found if span.name.rsplit(".", 1)[-1] == name)
