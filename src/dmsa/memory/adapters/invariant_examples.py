"""把重复实测的父版失败输入和通过对照作为数据附在既有回执上。"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dmsa.errors import DMSAError
from dmsa.memory.adapters.invariant import PREFIX as BASE_PREFIX
from dmsa.memory.adapters.invariant import InvariantBaseline, invariant_delta, parse_baseline

PREFIX = "[invariant-examples/v1]\n"
Example = tuple[str, str, str]


def detail_kind(record: InvariantBaseline) -> str:
    """把对应的配方、父版、来源和计数一并绑定到主回执。"""
    return "invariant_detail:" + hashlib.sha256(record.encode().encode()).hexdigest()


@dataclass(frozen=True)
class Examples:
    """顺序与主回执中的失败样本、通过对照一致。"""

    record: InvariantBaseline
    values: tuple[Example, ...]

    def encode(self) -> str:
        """产生可写入单条工具消息的紧凑回执。"""
        return PREFIX + json.dumps(
            [json.loads(self.record.encode()[len(BASE_PREFIX) :]), self.values],
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def lines(self) -> tuple[str, ...]:
        """带角色逐行引用经过校验的三个观测字段。"""
        return tuple(
            label
            + "="
            + json.dumps(
                dict(zip(("input", "expected", "observed"), row, strict=True)),
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for label, row in zip(
                ("parent_failure_example", "parent_control_example"), self.values, strict=False
            )
        )


def parse_examples(text: str) -> Examples | None:
    """验证结构和各组观测值的真值，只允许可完整引用的短单行。"""
    if not text.startswith(PREFIX) or len(text) > 1500:
        return None
    try:
        payload, values = json.loads(text[len(PREFIX) :])
        record = parse_baseline(BASE_PREFIX + json.dumps(payload))
        if (
            not record
            or not record.failing
            or not isinstance(values, list)
            or len(values) != 1 + bool(record.control)
        ):
            return None
        rows = []
        for i, row in enumerate(values):
            if not (
                isinstance(row, list)
                and len(row) == 3
                and all(isinstance(v, str) and 0 < len(v) <= 140 and v.isprintable() for v in row)
            ):
                return None
            a, b, c = row
            if (b == c) != (i == 1):
                return None
            rows.append((a, b, c))
        return Examples(record, tuple(rows))
    except (TypeError, ValueError, RecursionError):
        return None


def invariant_examples(
    record: InvariantBaseline, observations: Sequence[Mapping[str, Example]]
) -> str:
    """输入每次运行的完整检查名到（输入、期望、实测）文本映射；变化或缺项时拒绝。"""
    if len(observations) < 2 or not all(run == observations[0] for run in observations):
        raise DMSAError("example observations did not repeat")
    if any(
        not isinstance(row, tuple) or len(row) != 3 or any(not isinstance(v, str) for v in row)
        for row in observations[0].values()
    ):
        raise DMSAError("malformed example observation")
    flags = [
        {key: wanted == actual for key, (_, wanted, actual) in run.items()} for run in observations
    ]
    invariant_delta(record, record.recipe, flags[0], flags)
    cases = [key for key in (record.failing, record.control) if key]
    receipt = Examples(record, tuple(observations[0][k] for k in cases)).encode()
    if not parse_examples(receipt):
        raise DMSAError("no complete failure example fits the receipt")
    return receipt
