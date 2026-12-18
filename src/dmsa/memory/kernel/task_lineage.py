"""项目通知的原件、转发与撤回。只缓存摘要和位置，查询时从已授权原文取值。"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass, field

from dmsa.memory.kernel.task_fields import Fact, events

_ID = r"[A-Za-z0-9_-]{1,40}"
_TAG = re.compile(rf"【(?:(原件|撤回)\s+({_ID})|转发\s+({_ID})\s+自\s+({_ID}))】")
Records = list[tuple[str, str]]
Position = tuple[int, int]


def _digest(text: str) -> bytes:
    return hashlib.sha256(text.encode()).digest()


@dataclass(frozen=True)
class Supported:
    """一项取值的代表片段及仍有效的声明数，不推断真实签发人。"""

    fact: Fact
    originals: int
    forwards: int
    unmarked: int

    def metadata(self) -> dict[str, dict[str, int]]:
        """未标原件时沿用旧响应。"""
        if not self.originals:
            return {}
        return {
            "lineage": {
                "declared_originals": self.originals,
                "forwards": self.forwards,
                "unmarked": self.unmarked,
            }
        }


@dataclass
class _Field:
    """留一处字段位置，最后一个支持撤销后仍能报告缺失。"""

    anchor: Position
    values: dict[bytes, dict[int, Position]] = field(default_factory=dict)


@dataclass
class _Projection:
    """只保存位置和不可逆摘要。原件只有在对应字段仍生效时才计数。"""

    labels: dict[bytes, int] = field(default_factory=dict)
    roots: dict[int, int] = field(default_factory=dict)
    children: dict[int, list[int]] = field(default_factory=dict)
    retired: set[int] = field(default_factory=set)
    signatures: dict[int, tuple[tuple[bytes, bytes], ...]] = field(default_factory=dict)
    fields: dict[bytes, _Field] = field(default_factory=dict)
    offsets: dict[int, int] = field(default_factory=dict)

    def _withdraw(self, row: int) -> None:
        pending = [row]
        while pending:
            current = pending.pop()
            self.retired.add(current)
            pending.extend(self.children.get(current, ()))
        # 转发没有改写过字段。撤销原件仅删除这份支持，不让曾被更正的旧值复活。
        for key, value in self.signatures.get(row, ()):
            group = self.fields[key].values
            if value in group:
                group[value].pop(row, None)
                if not group[value]:
                    del group[value]

    def append(self, subject: str, index: int, cid: str, text: str) -> bool:
        """按消息顺序应用事件。父节点必须先存在，故不会构成环。"""
        line = text.strip()
        if not line.startswith(subject):
            return False
        tail = line[len(subject) :].lstrip()
        tag = _TAG.match(tail)
        if tag is None and ("【" in tail or "】" in tail):
            return False
        offset = 0
        parent = None
        if tag:
            kind, name, copy, origin = tag.groups()
            label = _digest(name or copy)
            rest = tail[tag.end() :].strip()
            if "【" in rest or "】" in rest:
                return False
            if kind == "撤回":
                if rest not in ("", "。") or label not in self.labels:
                    return False
                self._withdraw(self.labels[label])
                return True
            if label in self.labels:
                return False
            if origin:
                parent = self.labels.get(_digest(origin))
                if parent is None or parent in self.retired:
                    return False
                self.children.setdefault(parent, []).append(index)
            self.labels[label] = index
            self.roots[index] = index if parent is None else self.roots[parent]
            if parent is not None and rest in ("", "。"):
                return True
            offset = len(line) - len(subject) - len(rest)
        facts = events(subject, cid, text, offset)
        if not facts:
            return False
        signature = tuple((_digest(f.field), _digest(f.value)) for f in facts)
        if parent is not None:
            return signature == self.signatures[self.roots[parent]]
        self.offsets[index] = offset
        if tag:
            self.signatures[index] = signature
        for n, (key, value) in enumerate(signature):
            pos = (index, n)
            item = self.fields.setdefault(key, _Field(pos))
            if facts[n].change:
                item.values.clear()
            item.values.setdefault(value, {})[index] = pos
        return True

    def read(self, subject: str, records: Records) -> dict[str, list[Supported]]:
        """仅回读字段名和各候选值的代表原文。已撤回的依据不交付。"""
        parsed: dict[int, list[Fact]] = {}

        def resolve(pos: Position) -> Fact:
            i, n = pos
            if i not in parsed:
                cid, text = records[i]
                parsed[i] = events(subject, cid, text, self.offsets[i]) or []
            return parsed[i][n]

        counts: dict[int, int] = {}
        for row, root in self.roots.items():
            if row != root and row not in self.retired:
                counts[root] = counts.get(root, 0) + 1
        result: dict[str, list[Supported]] = {}
        for group in self.fields.values():
            options: list[Supported] = []
            for origins in group.values.values():
                marked = [i for i in origins if i in self.roots]
                pick = marked[0] if marked else next(iter(origins))
                options.append(
                    Supported(
                        resolve(origins[pick]),
                        len(marked),
                        sum(counts.get(i, 0) for i in marked),
                        len(origins) - len(marked),
                    )
                )
            key = options[0].fact.field if options else resolve(group.anchor).field
            result[key] = options
        return result


@dataclass(frozen=True)
class Work:
    """本次投影处理的事件数，不包括原文扫描、权限校验及结果取值。"""

    reused: int
    applied: int


class ProjectionCache:
    """每实例至多八个项目。只在原始有序前缀逐项一致时追加，历史查询单独重建。"""

    def __init__(self) -> None:
        """由调用者持有存储锁，缓存不跨实例。"""
        self._entries: OrderedDict[
            tuple[bytes, bytes], tuple[tuple[tuple[str, bytes], ...], _Projection]
        ] = OrderedDict()
        self.last_work = Work(0, 0)

    def project(
        self, scope: str, subject: str, records: Records, *, historical: bool
    ) -> dict[str, list[Supported]] | None:
        """先取出再更新，处理失败时不保留中间投影。"""
        key = (_digest(scope), _digest(subject))
        stamps = tuple((cid, _digest(text)) for cid, text in records)
        prior = None if historical else self._entries.pop(key, None)
        projection = _Projection()
        reused = 0
        if prior and stamps[: len(prior[0])] == prior[0]:
            reused = len(prior[0])
            projection = prior[1]
        for i in range(reused, len(records)):
            if not projection.append(subject, i, *records[i]):
                self.last_work = Work(reused, i - reused + 1)
                return None
        result = projection.read(subject, records)
        self.last_work = Work(reused, len(records) - reused)
        if not historical:
            self._entries[key] = (stamps, projection)
            if len(self._entries) > 8:
                self._entries.popitem(last=False)
        return result
