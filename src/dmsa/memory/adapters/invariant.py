"""把同一父版反复观测的检查结果冻结为指纹，逐项阻止已通过检查退步。"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

from dmsa.errors import DMSAError

PREFIX = "[invariant-baseline/v1]\n"
_HASH = re.compile("[0-9a-f]{64}")
_NODE = re.compile(r"([\w./-]+\.py)::(?:[A-Za-z_]\w*::)?test_\w+")
_CHECK = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,159}")


def _fingerprint(rows: Mapping[str, bool]) -> str:
    content = json.dumps(dict(rows), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()


def _stable(runs: Sequence[Mapping[str, bool]]) -> Mapping[str, bool]:
    if len(runs) < 2 or not runs[0]:
        raise DMSAError("two complete nonempty observations required")
    for sample in runs:
        if any(
            type(v) is not bool or not isinstance(k, str) or not _CHECK.fullmatch(k)
            for k, v in sample.items()
        ):
            raise DMSAError("invalid observation")
        if sample != runs[0]:
            raise DMSAError("observations did not repeat")
    return runs[0]


@dataclass(frozen=True)
class InvariantBaseline:
    """一条旧测试来源、固定检查配方和逐项观测的摘要。"""

    source: str
    node: str
    revision: str
    recipe: str
    baseline: str
    passed: int
    total: int
    failing: str
    control: str

    def encode(self) -> str:
        """生成只含固定字段、可作为单条 Add 工具消息保存的数据。"""
        return PREFIX + json.dumps(asdict(self), separators=(",", ":"))


def parse_baseline(text: str) -> InvariantBaseline | None:
    """拒绝截断、非法路径、无正对照和不完整指纹。"""
    if not text.startswith(PREFIX) or len(text) > 1500:
        return None
    try:
        event = InvariantBaseline(**json.loads(text[len(PREFIX) :]))
        match = _NODE.fullmatch(event.node)
        if not match:
            return None
        path = PurePosixPath(match[1])
        if (
            path.is_absolute()
            or ".." in path.parts
            or path.as_posix() != match[1]
            or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", event.revision)
            or not all(_HASH.fullmatch(x) for x in (event.source, event.recipe, event.baseline))
            or type(event.passed) is not int
            or type(event.total) is not int
            or not 0 < event.passed <= event.total <= 100000
            or not isinstance(event.failing, str)
            or not isinstance(event.control, str)
            or bool(event.failing) != (event.passed < event.total)
            or (event.failing and not _CHECK.fullmatch(event.failing))
            or (
                event.control
                and (
                    not event.failing
                    or not _CHECK.fullmatch(event.control)
                    or event.control == event.failing
                    or event.control.split(".")[-2:] != event.failing.split(".")[-2:]
                )
            )
        ):
            return None
        return event
    except (TypeError, ValueError, RecursionError):
        return None


def _control(failing: str, rows: Mapping[str, bool]) -> str:
    """在同一项检查中，优先选改动条件最少的通过样本。"""
    parts = failing.split(".")
    controls = (
        key for key, ok in rows.items() if ok and failing and key.split(".")[-2:] == parts[-2:]
    )

    # 选同一操作及检查，只差尽量少的场景条件；稳定排序保证同批观测生成同一回执。
    def distance(key: str) -> tuple[int, str]:
        other = key.split(".")
        return sum(a != b for a, b in zip(parts, other, strict=False)) + abs(
            len(parts) - len(other)
        ), key

    return min(controls, key=distance, default="")


def invariant_baseline(
    source: str, node: str, revision: str, recipe: str, runs: Sequence[Mapping[str, bool]]
) -> InvariantBaseline:
    """用至少两次独立且一致的检查生成有出处的基线。"""
    rows = _stable(runs)
    failing = min((key for key, ok in rows.items() if not ok), default="")
    control = _control(failing, rows)
    record = InvariantBaseline(
        source,
        node,
        revision,
        recipe,
        _fingerprint(rows),
        sum(rows.values()),
        len(rows),
        failing,
        control,
    )
    if not parse_baseline(record.encode()):
        raise DMSAError("invalid invariant baseline or no passing control")
    return record


def invariant_delta(
    record: InvariantBaseline,
    recipe: str,
    parent: Mapping[str, bool],
    runs: Sequence[Mapping[str, bool]],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """只比较同配方、同检查全集；分别返回退步与改善的检查名。"""
    current = _stable(runs)
    if (
        not parse_baseline(record.encode())
        or not all(type(x) is bool for x in parent.values())
        or (
            recipe != record.recipe
            or _fingerprint(parent) != record.baseline
            or current.keys() != parent.keys()
            or len(parent) != record.total
            or sum(parent.values()) != record.passed
            or (record.failing and parent.get(record.failing) is not False)
            or (record.control and parent.get(record.control) is not True)
        )
    ):
        raise DMSAError("invariant recipe, baseline or check set differs")
    lost = tuple(sorted(k for k in parent if parent[k] and not current[k]))
    gained = tuple(sorted(k for k in parent if current[k] and not parent[k]))
    return lost, gained


def invariant_witness(
    record: InvariantBaseline,
    recipe: str,
    parent: Mapping[str, bool],
    runs: Sequence[Mapping[str, bool]],
) -> tuple[str, str, str]:
    """守住父版所有通过项，检查回执中指定的失败项，返回状态、失败样本和仍通过的对照。"""
    lost, _ = invariant_delta(record, recipe, parent, runs)
    current = runs[0]
    if lost:
        state, case = "regressed", lost[0]
    elif record.failing and not current[record.failing]:
        state, case = "unresolved", record.failing
    else:
        return "verified", "", ""
    controls = {k: ok and current[k] for k, ok in parent.items()}
    return state, case, _control(case, controls)
