"""从调用方提供的当前 Python 源码中，为一次受限的补读选择连续原文。"""

from __future__ import annotations

import ast
import keyword
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Set
from dataclasses import dataclass
from pathlib import PurePosixPath

from dmsa.memory.coding.code_anchors import extract_anchors
from dmsa.memory.coding.models import CodingMemoryValidationError

_WORD = re.compile(r"[A-Za-z_]\w*")
_STOP = set(keyword.kwlist) | {
    "fix",
    "add",
    "allow",
    "support",
    "bug",
    "feature",
    "issue",
    "when",
    "for",
    "the",
    "from",
    "and",
    "with",
    "into",
    "this",
    "that",
    "self",
    "cls",
    "return",
    "def",
    "class",
    "true",
    "false",
    "none",
    "should",
    "not",
    "does",
    "get",
    "set",
    "use",
    "using",
}


def _terms(text: str) -> frozenset[str]:
    words = set()
    for word in _WORD.findall(text):
        words.add(word.lower())
        words.update(re.sub(r"([a-z])([A-Z])", r"\1_\2", word).lower().split("_"))
    return frozenset(w for w in words - _STOP if len(w) > 1)


def _inventory_path(path: str) -> bool:
    parts = PurePosixPath(path)
    return (
        parts.suffix == ".py"
        and not parts.is_absolute()
        and parts.as_posix() == path
        and ".." not in parts.parts
        and "\\" not in path
        and ":" not in path
    )


@dataclass(frozen=True)
class SourceRead:
    """一段当前版本的源码、精确行号与命中依据。"""

    path: str
    first: int
    lines: tuple[str, ...]
    reason: str
    symbol: str

    @property
    def numbered(self) -> str:
        """产生可核对的编号行。"""
        return "\n".join(f"{n}|{line}" for n, line in enumerate(self.lines, self.first))

    @property
    def text(self) -> str:
        """预算包含路径、行号及代码。"""
        return f"{self.path}\n{self.numbered}"


def _scopes(tree: ast.AST, parent: str = "") -> Iterator[tuple[int, int, str]]:
    for node in ast.iter_child_nodes(tree):
        owner = parent
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = f"{parent}.{node.name}" if parent else node.name
            yield (
                min([node.lineno, *(d.lineno for d in node.decorator_list)]),
                node.end_lineno or node.lineno,
                owner,
            )
        yield from _scopes(node, owner)


class SourceReader:
    """索引调用方允许读取的版本和文件，按问题与 Search 返回的可见文字补读一次。"""

    def __init__(self, files: Mapping[str, str]) -> None:
        """固定源码快照；原文中的路径只可匹配此清单。"""
        self._lines: dict[str, list[str]] = {}
        self._owners: dict[str, list[str]] = {}
        self._names: dict[str, set[tuple[str, str]]] = defaultdict(set)
        self._spans: dict[tuple[str, str], tuple[int, int]] = {}
        self._ambiguous: set[tuple[str, str]] = set()
        self._terms: dict[str, list[frozenset[str]]] = {}
        frequency: Counter[str] = Counter()
        for path, text in sorted(files.items()):
            if not _inventory_path(path):
                raise CodingMemoryValidationError(f"expected relative Python source path: {path}")
            lines = text.splitlines()
            owners = [""] * len(lines)
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError):
                tree = None
            if tree is not None:
                for first, last, name in _scopes(tree):
                    self._spans[path, name] = (first, last)
                    if (path, name) in self._names[name]:
                        self._ambiguous.add((path, name))
                    owners[first - 1 : last] = [name] * (last - first + 1)
                    for key in (name, name.rsplit(".", 1)[-1]):
                        self._names[key].add((path, name))
            terms = [_terms(line) for line in lines]
            for row in terms:
                frequency.update(row)
            self._lines[path], self._owners[path], self._terms[path] = lines, owners, terms
        total = sum(len(v) for v in self._lines.values())
        self._idf = {k: 1 + math.log((total + 1) / (v + 1)) for k, v in frequency.items()}

    def _anchors(self, evidence: str) -> tuple[set[str], set[tuple[str, str]]]:
        paths: set[str] = set()
        symbols: set[tuple[str, str]] = set()
        for hit in re.split(r"(?=\[request=)", evidence):
            anchors = extract_anchors(hit)
            declared = {a.path for a in anchors if a.path}
            for part in re.findall(r"\[path=([^\]\n]+)\]", hit):
                declared.update(part.split())
            allowed = declared.intersection(self._lines)
            paths.update(allowed)
            names = {a.symbol for a in anchors if a.symbol}
            for part in re.findall(r"\[symbol=([^\]\n]+)\]", hit):
                names.update(part.split())
            for name in names:
                matches = self._names.get(name, set())
                if declared:
                    matches = {(p, s) for p, s in matches if p in allowed}
                if len(matches) == 1 and not matches & self._ambiguous:
                    symbols.update(matches)
        return paths, symbols

    def _target_owner(self, target: tuple[str, str]) -> str | None:
        path, symbol = target
        matches = {key for key in self._names.get(symbol, ()) if key[0] == path}
        if len(matches) == 1 and not matches & self._ambiguous:
            return next(iter(matches))[1]
        return None

    def target_status(self, target: tuple[str, str], shown: Mapping[str, Set[int]]) -> str:
        """区分当前版本中缺失、已全部展示、仍有可读源码的历史目标。"""
        path, _ = target
        name = self._target_owner(target)
        if name is None:
            return "missing"
        seen = shown.get(path, frozenset())
        if any(n not in seen and owner == name for n, owner in enumerate(self._owners[path], 1)):
            return "unseen"
        return "already_shown"

    def read(
        self,
        query: str,
        evidence: str,
        shown: Mapping[str, Set[int]],
        *,
        token_count: Callable[[str], int],
        max_tokens: int = 256,
        target: tuple[str, str] | None = None,
        prefer_complete: bool = False,
        executed_lines: Mapping[str, Set[int]] | None = None,
    ) -> SourceRead | None:
        """从未展示的源码中取一个连续区间。

        executed_lines 给出当前快照中实际执行过的一基行号。传入时只有这些行能
        成为命中点，左右上下文限于同一作用域。空映射返回空结果。
        """
        if type(max_tokens) is not int or max_tokens < 1:
            raise CodingMemoryValidationError("max_tokens must be a positive integer")
        words = _terms(query)
        paths, symbols = self._anchors(evidence)
        if target is not None:
            owner = self._target_owner(target)
            if owner is None:
                return None
            symbols = {(target[0], owner)}
            if prefer_complete and executed_lines is None:
                first, last = self._spans[target[0], owner]
                seen = shown.get(target[0], frozenset())
                if not any(n in seen for n in range(first, last + 1)):
                    whole = SourceRead(
                        target[0],
                        first,
                        tuple(self._lines[target[0]][first - 1 : last]),
                        "history_symbol",
                        owner,
                    )
                    if token_count(whole.text) <= max_tokens:
                        return whole
        choices: list[tuple[float, str, int, str]] = []
        for path, rows in self._terms.items():
            seen = shown.get(path, frozenset())
            observed = None if executed_lines is None else executed_lines.get(path, frozenset())
            file_words = _terms(PurePosixPath(path).stem) & words
            owner_scores: dict[str, float] = {}
            for index, terms in enumerate(rows):
                if (
                    (not terms and (target is None or observed is None))
                    or index + 1 in seen
                    or (observed is not None and index + 1 not in observed)
                    or self._lines[path][index].lstrip().startswith("#")
                ):
                    continue
                owner = self._owners[path][index]
                if target is not None and (path, owner) not in symbols:
                    continue
                if owner not in owner_scores:
                    owner_scores[owner] = sum(
                        self._idf.get(w, 1) for w in sorted(_terms(owner) & words)
                    )
                score = sum(self._idf.get(w, 1) for w in sorted(terms & words))
                score += 0.6 * owner_scores[owner] + 2 * len(file_words)
                reason = "query"
                if (path, owner) in symbols:
                    score += 12
                    reason = "history_symbol"
                elif path in paths and score:
                    score += 4
                    reason = "history_path"
                if score:
                    choices.append(
                        (-score, path, index, "executed_line" if observed is not None else reason)
                    )
        for _, path, index, reason in sorted(choices):
            lines = self._lines[path]
            owner = self._owners[path][index]
            left = right = index
            selected = SourceRead(path, index + 1, (lines[index],), reason, owner)
            if token_count(selected.text) > max_tokens:
                continue
            seen = shown.get(path, frozenset())
            # 先保住命中行，向两侧交错补上下文；任何一侧都不能跨过已读行。
            blocked: set[int] = set()
            for _ in range(40):
                for step in (-1, 1):
                    if step in blocked:
                        continue
                    nxt = left - 1 if step == -1 else right + 1
                    if (
                        not 0 <= nxt < len(lines)
                        or nxt + 1 in seen
                        or (
                            (target is not None or executed_lines is not None)
                            and self._owners[path][nxt] != owner
                        )
                    ):
                        blocked.add(step)
                        continue
                    lo, hi = min(left, nxt), max(right, nxt)
                    enlarged = SourceRead(path, lo + 1, tuple(lines[lo : hi + 1]), reason, owner)
                    if token_count(enlarged.text) > max_tokens:
                        blocked.add(step)
                        continue
                    left, right, selected = lo, hi, enlarged
                if len(blocked) == 2:
                    break
            return selected
        return None
