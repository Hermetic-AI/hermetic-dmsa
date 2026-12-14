"""评测类型解析：payload → run_metadata → kind → 默认 ``unknown``。

产物形状不统一，多数通用产物既没有顶层 ``evaluation_type`` 也没有
``run_metadata.evaluation_type``；只按 payload 判定会让类型筛选长期失效。
本模块是唯一一处解析实现，索引摘要、榜单与运行列表共用同一口径，并同时
给出类型来源，便于前端解释「这个类型是怎么来的」。
"""

from __future__ import annotations

from typing import Any

UNKNOWN_TYPE = "unknown"
SOURCE_PAYLOAD = "payload"
SOURCE_RUN_METADATA = "run_metadata"
SOURCE_KIND = "kind"
SOURCE_DEFAULT = "default"
#: 能派生出具名评测类型的产物形状；``generic`` 不派生任何类型。
KIND_LABELS = ("coding", "vertical", "selftest")


def _text(value: Any) -> str:
    """把候选值规整成非空文本；非字符串、空串与 ``unknown`` 一律视为未声明。"""
    if isinstance(value, str) and value and value != UNKNOWN_TYPE:
        return value
    return ""


def declared_type(payload: dict[str, Any]) -> str:
    """返回产物顶层声明的评测类型；未声明或类型非法时返回 ``unknown``。"""
    value = payload.get("evaluation_type")
    return value if isinstance(value, str) and value else UNKNOWN_TYPE


def resolve(summary: dict[str, Any]) -> tuple[str, str]:
    """从索引摘要解析 ``(评测类型, 来源)``。

    解析顺序固定为 payload 声明 → ``run_metadata.evaluation_type`` →
    产物形状派生的 kind 标签 → ``unknown``；来源取值属于
    ``{payload, run_metadata, kind, default}``。
    """
    declared = _text(summary.get("evaluation_type"))
    if declared:
        return declared, SOURCE_PAYLOAD
    metadata = summary.get("run_metadata")
    if isinstance(metadata, dict):
        inner = _text(metadata.get("evaluation_type"))
        if inner:
            return inner, SOURCE_RUN_METADATA
    kind = summary.get("kind")
    if isinstance(kind, str) and kind in KIND_LABELS:
        return kind, SOURCE_KIND
    return UNKNOWN_TYPE, SOURCE_DEFAULT


def resolve_type(summary: dict[str, Any]) -> str:
    """只返回解析出的评测类型，丢弃来源。"""
    return resolve(summary)[0]
