"""SEARCH/REPLACE 块的自由文本输出协议：代码载荷不经过 JSON 字符串转义。

为什么存在：行区间 JSON 协议把多行代码塞进 ``replacement`` 字符串值后，schema 约束解码
在引号/换行上产生转义损坏（实测 boltons ``unterminated string literal``、humanize
``unexpected indent``，见 benchmarks/results/budget-ablation-1212-32b-out1024.json）。
本协议让模型用原始文本输出锚定代码块，解析后唯一匹配已展示行，再换算成行区间编辑，
复用 :mod:`benchmarks.coding.edit_application` 的落地与语法校验，证据纪律不变：
只允许编辑已展示的行。
"""

from __future__ import annotations

import json
import re
from typing import Any

from dmsa.memory import CodingMemoryValidationError

SEARCH_MARK = "<<<<<<< SEARCH"
SPLIT_MARK = "======="
END_MARK = ">>>>>>> REPLACE"


class SearchReplace:
    """解析原始文本 SEARCH/REPLACE 块，唯一匹配已展示行后换算成行区间编辑。"""

    schema: dict[str, Any] | None = None

    instruction = (
        "Make the requested Python change using SEARCH/REPLACE blocks. Each block is exactly:\n"
        "<<<<<<< SEARCH\n"
        "exact contiguous existing lines to find, without line-number prefixes\n"
        "=======\n"
        "replacement lines, keeping indentation\n"
        ">>>>>>> REPLACE\n"
        "Match the search text exactly. Edit only shown lines. "
        "Multiple blocks are allowed. Return no blocks to abstain.\n"
    )

    def __init__(self, files: dict[str, str], sources: dict[str, str]) -> None:
        """登记展示行：文件行号到原文的映射，匹配只在展示面上进行。"""
        self.files = files
        self.shown: dict[str, dict[int, str]] = {}
        for path, excerpt in sources.items():
            rows: dict[int, str] = {}
            for row in excerpt.splitlines():
                number, sep, text = row.partition("|")
                if sep and re.fullmatch(r"[1-9][0-9]{0,8}", number):
                    rows[int(number)] = text
            self.shown[path] = rows

    @staticmethod
    def complete(response: str) -> bool:
        """完整 = 空回答（弃权）或每个块都闭合且三种标记成对出现。"""
        text = response.strip()
        if not text:
            return True
        counts = [response.count(mark) for mark in (SEARCH_MARK, SPLIT_MARK, END_MARK)]
        return all(counts) and len(set(counts)) == 1

    @staticmethod
    def _blocks(response: str) -> list[tuple[list[str], list[str]]]:
        """按标记切块；缺任何一段视为残缺载荷。"""
        blocks: list[tuple[list[str], list[str]]] = []
        lines = response.splitlines()
        i = 0
        while i < len(lines):
            if lines[i].strip() != SEARCH_MARK:
                i += 1
                continue
            search: list[str] = []
            j = i + 1
            while j < len(lines) and lines[j].strip() != SPLIT_MARK:
                if lines[j].strip() == SEARCH_MARK:
                    raise CodingMemoryValidationError("nested search/replace block")
                search.append(lines[j])
                j += 1
            if j >= len(lines):
                raise CodingMemoryValidationError("incomplete search/replace block")
            replace: list[str] = []
            k = j + 1
            while k < len(lines) and lines[k].strip() != END_MARK:
                replace.append(lines[k])
                k += 1
            if k >= len(lines):
                raise CodingMemoryValidationError("incomplete search/replace block")
            blocks.append((search, replace))
            i = k + 1
        return blocks

    @staticmethod
    def _shift_between(search_line: str, file_line: str) -> int | None:
        """两行内容一致时返回整体缩进平移量，否则 None；空行按 0 处理。"""
        if not search_line.strip() or not file_line.strip():
            return 0 if not search_line.strip() and not file_line.strip() else None
        if search_line.lstrip(" ") != file_line.lstrip(" "):
            return None
        return (len(file_line) - len(file_line.lstrip(" "))) - (
            len(search_line) - len(search_line.lstrip(" "))
        )

    @staticmethod
    def _shift(lines: list[str], delta: int) -> list[str]:
        """按落位平移量重锚替换行缩进，空行不动。"""
        if delta == 0:
            return lines
        out: list[str] = []
        for line in lines:
            if not line.strip():
                out.append(line)
            elif delta > 0:
                out.append(" " * delta + line)
            else:
                out.append(line[min(-delta, len(line) - len(line.lstrip(" "))) :])
        return out

    def _match(self, search: list[str]) -> tuple[str, int, int, int]:
        """要求搜索文本（允许恒定缩进平移）在展示面上唯一落位，否则拒绝。

        缩进平移档的实测依据：humanize 行模型把 8/12 空格的块整体写成 4/8
        （内容逐字正确），唯一落位校验仍然把关，替换行按同平移量回锚。
        """
        hits: list[tuple[str, int, int, int]] = []
        span = len(search)
        for path, rows in self.shown.items():
            body = self.files.get(path)
            if body is None or not rows:
                continue
            file_lines = body.splitlines()
            for first in range(1, len(file_lines) - span + 2):
                delta: int | None = None
                matched = True
                for off in range(span):
                    shift = self._shift_between(
                        search[off], file_lines[first - 1 + off]
                    )
                    if shift is None:
                        matched = False
                        break
                    if not search[off].strip():
                        continue
                    if delta is None:
                        delta = shift
                    elif shift != delta:
                        matched = False
                        break
                if not matched:
                    continue
                if all(
                    rows.get(first + off) == file_lines[first - 1 + off]
                    for off in range(span)
                ):
                    hits.append((path, first, first + span - 1, delta))
        if not hits:
            raise CodingMemoryValidationError("search text is not contiguous shown lines")
        if len(hits) > 1:
            raise CodingMemoryValidationError("search text matches more than one shown region")
        return hits[0]

    @staticmethod
    def _strip_row_numbers(lines: list[str]) -> list[str]:
        """剥掉展示面的「N|」行号前缀：模型常把编号原样抄进块内容。"""
        return [re.sub(r"^\d{1,9}\|", "", line) for line in lines]

    @staticmethod
    def _strip_trailing_newlines(lines: list[str]) -> list[str]:
        r"""剥行尾字面量「\n」：模型按 JSON 习惯把自由文本每行以转义换行收尾。"""
        return [re.sub(r"\\r?n\s*$", "", line) for line in lines]

    @staticmethod
    def _unescape_quotes(lines: list[str]) -> list[str]:
        r"""剥一层 JSON 习惯的引号转义：模型在自由文本里也常写 \" 与 \'。"""
        return [line.replace('\\"', '"').replace("\\'", "'") for line in lines]

    def _variants(
        self, search: list[str], replace: list[str]
    ) -> list[tuple[list[str], list[str]]]:
        r"""容错阶梯：原样 → 剥行号前缀 → 剥行尾字面量 \n → 剥引号转义（累积）。"""
        stripped = (self._strip_row_numbers(search), self._strip_row_numbers(replace))
        clean = (
            self._strip_trailing_newlines(stripped[0]),
            self._strip_trailing_newlines(stripped[1]),
        )
        pairs = [
            (search, replace),
            stripped,
            clean,
            (self._unescape_quotes(clean[0]), self._unescape_quotes(clean[1])),
        ]
        seen: set[tuple[str, ...]] = set()
        ladder: list[tuple[list[str], list[str]]] = []
        for candidate, payload in pairs:
            key = tuple(candidate)
            if key in seen:
                continue
            seen.add(key)
            ladder.append((candidate, payload))
        return ladder

    def _replacement(
        self, body: str, first: int, last: int, payload: list[str]
    ) -> str:
        """REPLACE 侧独立择优：原样 / 剥引号转义，取落地后整文件语法成立者。

        为什么与 SEARCH 侧解耦：实测行 1 的 SEARCH 在剥前缀档即命中，而载荷仍带
        JSON 习惯引号转义，同变换救不了；两侧伪影成因不同。落地口径与
        :mod:`benchmarks.coding.edit_application` 一致——按合并后整文件 ``compile``。
        转换越少越优先（保真）；都不成立时取原样，把语法错误留给落地校验。
        """
        cleaned = self._strip_trailing_newlines(payload)
        options: list[str] = []
        for lines in (
            payload,
            cleaned,
            self._unescape_quotes(cleaned),
            self._unescape_quotes(payload),
        ):
            text = "\n".join(lines)
            if text not in options:
                options.append(text)
        original = body.splitlines()
        for text in options:
            merged = original[: first - 1] + text.splitlines() + original[last:]
            try:
                compile("\n".join(merged), "<edit>", "exec", dont_inherit=True)
            except (SyntaxError, ValueError):
                continue
            return text
        return options[0]

    def _match_core(
        self, search: list[str], replace: list[str]
    ) -> tuple[str, int, int, int, list[str]]:
        """整块落不上时剪掉纯上下文：只留精确命中的连续核心行，两侧未命中行必须完全相同。

        实测第 4 种失败模式：模型把上下文行复述失真（humanize 把
        ``math.isfinite(value)`` 写成 ``math.isfinite(float(value))``），真正的改行
        是精确的。上下文行若在 SEARCH/REPLACE 两侧一致即无编辑意图，剪掉不损语义；
        两侧不一致说明模型想改一行落不上的行，按证据纪律拒绝。
        """
        if len(search) != len(replace):
            raise CodingMemoryValidationError("search text is not contiguous shown lines")
        total = len(search)
        for span in range(total - 1, 0, -1):
            for start in range(0, total - span + 1):
                stop = start + span
                if any(
                    replace[k] != search[k]
                    for k in range(total)
                    if not (start <= k < stop)
                ):
                    continue
                try:
                    path, first, last, delta = self._match(search[start:stop])
                except CodingMemoryValidationError:
                    continue
                return path, first, last, delta, replace[start:stop]
        raise CodingMemoryValidationError("search text is not contiguous shown lines")

    def expand(self, response: str) -> str:
        """把原始文本块翻译成标准行区间编辑 JSON，交给原子编辑器落地。"""
        blocks = self._blocks(response)
        edits = []
        for search, replace in blocks:
            if not search or all(not line.strip() for line in search):
                raise CodingMemoryValidationError("empty search block")
            if all(not line.strip() for line in self._strip_row_numbers(search)):
                raise CodingMemoryValidationError("empty search block")
            failure: CodingMemoryValidationError | None = None
            for candidate, payload in self._variants(search, replace):
                if all(not line.strip() for line in candidate):
                    continue
                try:
                    path, first, last, delta = self._match(candidate)
                    lines = payload
                except CodingMemoryValidationError as exc:
                    failure = failure or exc
                    try:
                        path, first, last, delta, lines = self._match_core(
                            candidate, payload
                        )
                    except CodingMemoryValidationError as exc2:
                        failure = failure or exc2
                        continue
                edits.append(
                    {
                        "file": path,
                        "first": first,
                        "last": last,
                        "replacement": self._replacement(
                            self.files[path], first, last, self._shift(lines, delta)
                        ),
                    }
                )
                break
            else:
                raise CodingMemoryValidationError(
                    str(failure or "empty search block")
                ) from None
        return json.dumps({"edits": edits})
