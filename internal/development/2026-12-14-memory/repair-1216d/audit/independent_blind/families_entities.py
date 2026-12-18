"""同名实体相邻更新题族的独立推断。"""

from __future__ import annotations

from typing import Any

from helpers import answer, need, text_of, value_for_entity

from benchmarks.memory_api.gold_models import ProbeGold
from benchmarks.memory_api.spec import CaseSpec, SideSpec


def _entities(docs: list[str]) -> list[tuple[str, str]]:
    """从两份原始记录中读取被比较的实体名称。"""
    pairs: list[tuple[str, str]] = []
    for text in docs[:2]:
        if " lists " in text:
            name = text.split(" lists ", 1)[0].removeprefix("At ")
        elif "的" in text:
            name = text.split("的", 1)[0]
        else:
            raise ValueError(f"无法识别实体名：{text}")
        pairs.append((name.strip(), text))
    return pairs


def infer_entity(
    case: CaseSpec, side: SideSpec, request: dict[str, Any]
) -> tuple[ProbeGold, list[str], str] | None:
    """选择查询所指实体的现行值，排除相邻实体及其旧值。"""
    if case.family != "overlapping_names":
        return None
    docs = text_of(side)
    entities = _entities(docs)
    query = request["query"]
    selected_name: str | None = None
    for token, match_value in (("春", "春茶"), ("秋", "秋茶")):
        if token in query and any(match_value in name for name, _ in entities):
            selected_name = next(name for name, _ in entities if match_value in name)
            break
    if selected_name is None:
        exact = [(name, text) for name, text in entities if name in query]
        if exact:
            selected_name = max((name for name, _ in exact), key=len)
        else:
            selected_name = max(
                (name for name, _ in entities),
                key=lambda name: len(set(name) & set(query)),
            )
            need(len(set(selected_name) & set(query)) >= 2, case.case_id)
    current: dict[str, str] = {}
    stale: list[str] = []
    for name, original in entities:
        correction = next((text for text in docs[2:] if name in text), None)
        if correction is None:
            current[name] = original
        else:
            current[name] = correction
            stale.append(value_for_entity(original))
    selected_text = current[selected_name]
    selected_value = value_for_entity(selected_text)
    other_values = tuple(
        value_for_entity(current[name]) for name, _ in entities if name != selected_name
    )
    return (
        answer(selected_value, scoped=other_values, stale=tuple(stale)),
        [selected_text],
        f"目标实体为 {selected_name}，与邻近同名对象分别处理",
    )
