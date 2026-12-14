"""按字符位置匹配修改与测试；每个文件独立保留最后一次修改。"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from dmsa.memory.adapters.code import TEST, Patch, Span, match_rank, patches
from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.coding.models import SourceMessage

PREDICTION = re.compile(r"\b(?:might|should|would|maybe|could|will)\b|预计|应该", re.I)
# 套件级匿名汇总(如「theme suite: 4 passed」): 冠词词元指向某个套件作用域,
# 只有该作用域与被改模块相关时才可能验证补丁 (方案 §4.1: 匿名统计只证明
# 某个套件有结果, 需要命名检查/对应改动/明确运行范围才给强验证).
SUITE_AGGREGATE = re.compile(r"\b([\w.-]+)[ _]suite\b\s*:", re.I)
# 弱绑定词元: 长度 ≥4 的英文标识符词, 比较时允许前缀包含 (arguments↔argument).
_SCOPE_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")


def _tokens(text: str) -> set[str]:
    """取小写英文词元集合, 供作用域相关性比较.

    去掉 ``test_`` 前缀再比较, 让 ``test_arguments`` 能与任务描述里的
    ``argument`` 按前缀包含命中 (方案 §4.1 ce6 的跨文件正确匹配).
    """
    return {
        word[5:] if word.startswith("test_") else word
        for word in (m.group(0).lower() for m in _SCOPE_WORD.finditer(text))
    }


def _word_parts(text: str) -> set[str]:
    """按字母数字边界拆 snake_case / camelCase 子词（≥3 字符）, 小写.

    ``cross_tenant_leak`` 这类整体词元按前缀比较会漏掉与补丁正文 ``tenant``
    的相关, 拆子词后取精确交集 (方案 §4.1 ce10 的多对多附加验证).
    """
    return {m.group(0).lower() for m in re.finditer(r"[A-Za-z0-9]{3,}", text)}


def _scope_related(test_line: str, patch_path: str, context: str) -> bool:
    """测试行词元与补丁路径或当前任务描述是否相关.

    相关 = 任一测试词元与任一上下文词元互为前缀, 或 snake_case 拆分后的子词
    有精确交集; 不相关时匿名/包范围回退/附加验证都不给强验证, 防止无关套件
    或同包异模块测试被当成证据 (方案 §4.1 ce9/x2/ce3).
    """
    left = _tokens(test_line)
    right = _tokens(patch_path) | _tokens(context)
    if any(a.startswith(b) or b.startswith(a) for a in left for b in right):
        return True
    return bool(_word_parts(test_line) & _word_parts(f"{patch_path}\n{context}"))


@dataclass(frozen=True)
class Verdict:
    """测试的来源位置和所验证的补丁。"""

    patch: Patch
    line: str
    span: Span
    passed: bool
    turn: int


def _outside(text: str, start: int, end: int) -> Iterator[tuple[int, str]]:
    for line in text[start:end].splitlines(keepends=True):
        yield start, line.rstrip("\r\n")
        start += len(line)


def _resolve_multi_named(
    line: str,
    offset: int,
    index: int,
    turn: int,
    pending: dict[str, Patch],
    unique_names: list[str],
) -> Iterator[Verdict]:
    """多具名单行的逐对消歧（方案 §4.1: 一个补丁对应多项检查的多对多关系）.

    每个具名测试按文件名对应（rank 2）唯一解析到一个待测补丁、且整行判定为
    全通过时, 按各测试在行内的位置产出独立验证区间; 否则不产出任何绑定,
    留待确认（不能为了覆盖率把每个测试都挂到每个补丁）.
    """
    if line_verdict(line) != "PASSED" or PREDICTION.search(line):
        return
    resolutions: list[tuple[str, str]] = []
    for name in unique_names:
        matched = [path for path, patch in pending.items() if match_rank(name, patch.path) == 2]
        if len(matched) != 1:
            return
        resolutions.append((name, matched[0]))
    for name, path in resolutions:
        # 证据区间盖到完整测试节点(含 ::node 后缀), 字段级归因按完整节点核对.
        node = re.search(re.escape(name) + r"::[\w.\[\]-]+(?:::[\w.\[\]-]+)*", line)
        text = node.group(0) if node else name
        start = offset + (node.start() if node else line.find(name))
        yield Verdict(
            pending[path],
            line.strip()[:200],
            Span("validation", index, start, start + len(text)),
            True,
            turn,
        )


def verdicts(messages: tuple[SourceMessage, ...]) -> Iterator[Verdict]:
    """未命名的同消息测试只能验证唯一待测修改；重写同一路径替换待测版本.

    包范围回退与匿名汇总都是弱绑定: 还要求测试行与补丁路径或当前任务描述
    词元相关, 无关套件的通过汇总不再产生验证证据 (方案 §4.1 ce9/x2 反例).
    """
    pending: dict[str, Patch] = {}
    turn = 0
    for index, msg in enumerate(messages):
        if msg.role == "user":
            pending.clear()
            turn = index
            continue
        parts = patches(msg, index)
        pos = 0
        for patch in [*parts, None]:
            end = patch.span.start if patch else len(msg.content)
            target: str | None = None
            named_scope = False
            for offset, line in _outside(msg.content, pos, end):
                named = TEST.findall(line)
                explicit = [
                    p
                    for p in pending
                    if re.search(r"(?<![\w./-])" + re.escape(p) + r"(?![\w./-])", line)
                ]
                if named:
                    named_scope = True
                    unique_names = sorted(set(named))
                    if len(unique_names) > 1:
                        # 多具名单行（方案 §4.1 ce2）: 每个具名测试都能按文件名
                        # 对应唯一解析到一个待测补丁、且整行全通过时, 逐对产出
                        # 验证; 任一无法唯一解析或整行含失败信号时留待确认.
                        yield from _resolve_multi_named(
                            line, offset, index, turn, pending, unique_names
                        )
                        continue
                    ranks = {
                        p: max((match_rank(t, p) for t in named), default=0) for p in pending
                    }
                    best = max(ranks.values(), default=0)
                    matches = [p for p, rank in ranks.items() if rank == best and rank > 0]
                    target = matches[0] if len(matches) == 1 and len(set(named)) == 1 else None
                    if (
                        target
                        and best == 1
                        and not _scope_related(line, pending[target].path, messages[turn].content)
                    ):
                        target = None
                elif explicit:
                    named_scope = True
                    target = explicit[0] if len(explicit) == 1 else None
                elif not named_scope:
                    target = next(iter(pending)) if len(pending) == 1 else None
                    if target and pending[target].span.index != index:
                        target = None
                    if (
                        target
                        and SUITE_AGGREGATE.search(line)
                        and not _scope_related(
                            line, pending[target].path, messages[turn].content
                        )
                    ):
                        target = None
                if not target or PREDICTION.search(line):
                    continue
                state = line_verdict(line)
                if state:
                    yield Verdict(
                        pending[target],
                        line.strip()[:200],
                        Span("validation", index, offset, offset + len(line)),
                        state != "FAILED",
                        turn,
                    )
            if patch:
                pending[patch.path] = patch
                pos = patch.span.end
