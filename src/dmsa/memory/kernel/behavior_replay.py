"""把工具实测的跨版本输入输出关系原样绑定到单条证据。服务端仅解析数据。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

_PREFIX = "[behavior-replay v1]"
_HASH = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
_IDENT = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
_LOCATION = re.compile(rf"([\w./-]+\.py)::({_IDENT})")
_ROW = re.compile(rf"({_IDENT}) ({_IDENT}) ([\w-]+) ([\w-]+)")


@dataclass(frozen=True)
class _Receipt:
    subject: str
    action: str
    node: str
    probe: str
    reference: str
    current: str
    helpers: tuple[str, ...]
    examples: tuple[tuple[str, str], ...]
    rows: tuple[tuple[str, str, str, str], ...]


def _parse(text: str) -> _Receipt | None:
    lines = text.splitlines()
    if not 9 <= len(lines) <= 25 or lines[0] != _PREFIX:
        return None
    fields = {}
    for key, line in zip(
        ("subject", "action", "test", "probe", "reference", "current"), lines[1:7], strict=True
    ):
        name, sep, value = line.partition("=")
        if not sep or name != key:
            return None
        fields[key] = value
    node = _LOCATION.fullmatch(fields["test"])
    if (
        not re.fullmatch(r"[a-z][a-z0-9_]*(?: [a-z][a-z0-9_]*){0,5}", fields["subject"])
        or not re.fullmatch(rf"{_IDENT}(?:\+{_IDENT}){{0,3}}", fields["action"])
        or node is None
        or not node[1].startswith(("test/", "tests/"))
        or ".." in PurePosixPath(node[1]).parts
        or not node[2].split(".")[-1].startswith("test_")
        or not re.fullmatch(r"[0-9a-f]{64}", fields["probe"])
        or not all(re.fullmatch(_HASH, fields[k]) for k in ("reference", "current"))
        or fields["reference"] == fields["current"]
    ):
        return None
    body = lines[7:]
    helpers: tuple[str, ...] = ()
    if body[0].startswith("helpers="):
        helpers = tuple(body.pop(0).removeprefix("helpers=").split(" "))
        if len(helpers) != 2 or any(
            not _LOCATION.fullmatch(h)
            or h.startswith("/")
            or ".." in PurePosixPath(h.partition("::")[0]).parts
            for h in helpers
        ):
            return None
    examples = {}
    while body and body[0].startswith("example="):
        example = re.fullmatch(rf"example=({_IDENT}) ([A-Za-z0-9_-]{{1,32}})", body.pop(0))
        if not example or example[1] in examples:
            return None
        examples[example[1]] = example[2]
    rows = []
    used = set()
    changed: set[str] = set()
    controls: set[str] = set()
    for line in body:
        match = _ROW.fullmatch(line)
        if not match:
            return None
        key, metric, a, b = match.groups()
        if (key, metric) in used:
            return None
        used.add((key, metric))
        if metric == "helper.return":
            if not helpers or not {a, b} <= {"value", "address"}:
                return None
        else:
            if not all(re.fullmatch(r"0|[1-9]\d{0,5}", n) for n in (a, b)):
                return None
            (controls if a == b else changed).add(metric)
        rows.append((key, metric, a, b))
    if not changed or not changed <= controls:
        return None
    if set(examples) - {k for k, m in used if m != "helper.return"}:
        return None
    if any(m == "helper.return" and not any(x == k and y != m for x, y in used) for k, m in used):
        return None
    return _Receipt(
        fields["subject"],
        fields["action"],
        fields["test"],
        fields["probe"],
        fields["reference"],
        fields["current"],
        helpers,
        tuple(sorted(examples.items())),
        tuple(sorted(rows)),
    )


def _match(item: _Receipt, query: str, words: set[str]) -> int:
    subject = {s.removesuffix("s") for s in item.subject.split()}
    if subject <= words:
        return 2
    # 症状改写必须同时命中角色、输入关系、回调症状与适用的数据类型。
    if "sender" not in subject or ("sender" not in words and "发送者" not in query):
        return 0
    equal = re.search(r"\bequal\b|\bsame value\b|等值|值相等", query)
    if not equal or re.search(r"not equal|unequal|different values|值不相等", query):
        return 0
    callback = re.search(r"\b(callback|receiver|notify|notification)s?\b|回调|通知", query)
    types = {
        key.split(".")[0]
        for key, metric, a, b in item.rows
        if key.endswith(".equal_distinct") and metric == "callbacks" and a != b
    }
    mentioned = set(words)
    if "integer" in words or "整数" in query:
        mentioned.add("int")
    if "string" in words or "字符串" in query:
        mentioned.add("str")
    return int(bool(callback and types & mentioned))


def behavior_note(ranked: list[tuple[str, float, Mapping[str, object]]], query: str) -> str:
    """按主题、操作和版本对选择观测，分开列出有同一输入的佐证与矛盾。"""
    query = query.lower()
    words = {s.removesuffix("s") for s in re.findall(r"[a-z0-9_]+", query)}
    found: dict[_Receipt, tuple[int, str]] = {}
    for cid, _, row in ranked[:32]:
        if row["role"] != "tool" or not str(row["text"]).startswith(_PREFIX):
            continue
        record = _parse(str(row["text"]))
        if record and (score := _match(record, query, words)):
            found.setdefault(record, (score, cid))
    if not found:
        return ""
    # 先选题面最相符的版本组；同分沿用原有检索顺序。
    first = max(
        found,
        key=lambda r: (found[r][0], int(r.node.lower() in query), int(r.current[:12] in query)),
    )
    group = [
        r
        for r in found
        if (r.subject, r.action, r.reference, r.current)
        == (first.subject, first.action, first.reference, first.current)
    ]
    item = max(group, key=lambda r: (r.node.lower() in query, len(r.rows), len(r.examples)))
    cid = found[item][1]
    seen: dict[tuple[str, str], tuple[str, str, str]] = {}
    for r in group:
        for key, metric, a, b in r.rows:
            # 不同函数的内部返回值不是同一个测量指标。
            identity = (key, metric if metric != "helper.return" else str(r.helpers))
            old = seen.setdefault(identity, (a, b, found[r][1]))
            if old[:2] != (a, b):
                return (
                    f"behavior_conflict={item.action} {key} {metric} "
                    f"reference/current={old[0]}/{old[1]} @{old[2]} "
                    f"vs {a}/{b} @{found[r][1]}\n"
                )

    grouped: dict[tuple[str, str, str, str], list[str]] = {}
    for name, metric, a, b in item.rows:
        kind, _, relation = name.partition(".")
        grouped.setdefault((relation, metric, a, b), []).append(kind)
    changed = next(k for k in grouped if k[1] != "helper.return" and k[2] != k[3])
    control = next(k for k in grouped if k[1] == changed[1] and k[2] == k[3])
    lines = [
        f"behavior={item.action} reference={item.reference[:12]} "
        f"current={item.current[:12]} @{cid}",
        f"test={item.node}",
    ]
    for relation, metric, a, b in dict.fromkeys((changed, control, *grouped)):
        kinds = grouped[relation, metric, a, b]
        lines.append(f"{','.join(kinds)} {relation} {metric}: reference={a}, current={b}")
    if item.helpers:
        old_fn, new_fn = (h.partition("::")[2] for h in item.helpers)
        lines.append(
            f"reference helper={old_fn}, current helper={new_fn}. "
            "value=input value, address=id(input)"
        )
    for label, value in item.examples:
        lines.append(f"example {label}={value}")
    if any(k[0] == "equal_distinct" for k in grouped):
        lines.append("equal_distinct means equal values held by different objects.")
    # 只给同一变化提供佐证的另一条来源加引用，不拼接测量值。
    changes = {v for v in item.rows if v[1] != "helper.return" and v[2] != v[3]}
    for r in group:
        if (
            r != item
            and (r.node, r.probe) != (item.node, item.probe)
            and changes.intersection(r.rows)
        ):
            lines.append(f"corroborating_test={r.node} @{found[r][1]}")
            break
    return "\n".join(lines) + "\n"
