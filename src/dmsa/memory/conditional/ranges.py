"""将可比较的范围规范化，避免把无法判定当作全域。"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import chain
from typing import Any

from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.coding.models import require_identifier
from dmsa.memory.conditional.types import DomainField, Interval, Where

Registry = dict[str, DomainField]
Bound = str | tuple[str, ...] | Interval


def scalar(field: DomainField, value: str) -> str:
    """同一类型的等价值编译为相同的存储形式。"""
    require_identifier(value, field.name)
    if len(value) > 512:
        raise Invalid("condition too long")
    try:
        if field.kind == "date":
            return date.fromisoformat(value).isoformat()
        if field.kind == "version":
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", value):
                raise Invalid("invalid dotted version")
            parts = [int(x) for x in value.split(".")]
            return ".".join(map(str, parts))
        if field.kind == "number":
            if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
                raise Invalid("invalid decimal")
            n = Decimal(value)
            if not n:
                return "0"
            return value_from_decimal(n)
    except (ValueError, InvalidOperation) as exc:
        raise Invalid(f"invalid {field.kind}") from exc
    return value


def value_from_decimal(n: Decimal) -> str:
    """去除小数尾零，不按全局精度舍入。"""
    whole, _, fraction = format(n, "f").partition(".")
    return (whole + "." + fraction.rstrip("0")).rstrip(".")


def _key(f: DomainField, s: str) -> tuple[int, ...] | Decimal | str:
    if f.kind == "version":
        return tuple(map(int, s.split(".")))
    if f.kind == "number":
        return Decimal(s)
    return s


def _less(f: DomainField, a: str, b: str) -> bool:
    x, y = _key(f, a), _key(f, b)
    if isinstance(x, tuple) and isinstance(y, tuple):
        return x < y
    if isinstance(x, Decimal) and isinstance(y, Decimal):
        return x < y
    return str(x) < str(y)


def _finite(items: tuple[str, ...]) -> str | tuple[str, ...]:
    values = sorted(set(items))
    if not values:
        raise Invalid("empty alternatives")
    return values[0] if len(values) == 1 else tuple(values)


def compile_scope(fields: Registry, raw: Where, *, point: bool = False) -> Where:
    """只编译获准字段。别名重复、未知、无效边界一律拒绝。"""
    if not isinstance(raw, dict) or len(raw) > 32:
        raise Invalid("invalid condition object")
    result: Where = {}
    for name, v in raw.items():
        f = fields.get(name)
        if f is None or v is None:
            raise Invalid(f"unknown or unapproved condition: {name}")
        if f.name in result:
            raise Invalid("duplicate condition through alias")
        if isinstance(v, str):
            result[f.name] = scalar(f, v)
        elif point:
            raise Invalid("query needs single values")
        elif isinstance(v, Interval):
            a, b = scalar(f, v.start), scalar(f, v.stop)
            if f.kind == "enum" or not _less(f, a, b):
                raise Invalid("invalid interval")
            result[f.name] = Interval(a, b)
        elif isinstance(v, tuple) and len(v) <= 128:
            result[f.name] = _finite(tuple(scalar(f, x) for x in v))
        else:
            raise Invalid("invalid condition")
    return result


def _contains(f: DomainField, dim: Bound, value: str) -> bool:
    if isinstance(dim, Interval):
        return not _less(f, value, dim.start) and _less(f, value, dim.stop)
    return value == dim if isinstance(dim, str) else value in dim


def _common(f: DomainField, a: Bound, b: Bound) -> Bound | None:
    if isinstance(a, Interval) and isinstance(b, Interval):
        low = b.start if _less(f, a.start, b.start) else a.start
        high = a.stop if _less(f, a.stop, b.stop) else b.stop
        return Interval(low, high) if _less(f, low, high) else None
    if isinstance(a, Interval):
        return _common(f, b, a)
    items = (a,) if isinstance(a, str) else a
    keep = tuple(v for v in items if _contains(f, b, v))
    return _finite(keep) if keep else None


def intersect(fields: Registry, *scopes: Where) -> Where | None:
    """未提及的维度不收窄，显式未知不允许进入该步骤。"""
    result: Where = {}
    for name, v in chain.from_iterable(part.items() for part in scopes):
        if v is None:
            raise Invalid("unknown condition")
        old = result.get(name)
        common = v if old is None else _common(fields[name], old, v)
        if common is None:
            return None
        result[name] = common
    return result


def unpack(raw: dict[str, Any]) -> Where:
    """还原本模块保存的规范范围。"""
    return {
        k: Interval(**v) if isinstance(v, dict) else tuple(v) if isinstance(v, list) else v
        for k, v in raw.items()
    }


def witnesses(fields: Registry, changed: Where, others: list[Where]) -> list[dict[str, str]]:
    """取交集内一点，逐维切换到边界及旧规则中的相邻值。"""
    values: dict[str, set[str]] = {}
    for where in [changed, *others]:
        for k, v in where.items():
            if v is None:
                raise Invalid("unknown condition")
            options = values.setdefault(k, set())
            if isinstance(v, Interval):
                options.update((v.start, v.stop))
            elif isinstance(v, str):
                options.add(v)
            else:
                options.update(v)
    base = {}
    for k, options in values.items():
        dim = changed.get(k)
        base[k] = next(x for x in sorted(options) if dim is None or _contains(fields[k], dim, x))
    points = [base]
    for k, options in values.items():
        if k in changed and fields[k].kind == "enum":
            outside = "__other__"
            while outside in options:
                outside += "_"
            options.add(outside)
        points.extend({**base, k: v} for v in sorted(options) if v != base[k])
        if len(points) > 256:
            raise Invalid("probe budget exceeded")
    return points
