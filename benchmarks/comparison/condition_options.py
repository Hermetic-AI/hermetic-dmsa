"""逐题隔离的 01 子实验。候选仅用于排序，不自动批准。"""

from __future__ import annotations

from benchmarks.comparison.embedding import CHAT
from dmsa.console.comparison.store import Json
from dmsa.memory import (
    AdaptiveSchema,
    CodingMemory,
    CodingMemoryValidationError,
    local_condition_writer,
    local_extractor,
)
from dmsa.memory.adapters.semantic_conditions import extract


def _generate(prompt: str) -> str:
    head, _, data = prompt.rpartition("\n")
    return local_extractor(CHAT)(
        head + "\n\n只处理下面一条消息，将明确的要求、属性、偏好提取为条件。"
        "subject 直接复制原文中对象或属性的连续短语，缺少对象时复制整句。"
        "quote 一律复制完整原文。中文地点、时段等都使用 enum。不可使用示例值。\n" + data
    )


def collect(
    memory: CodingMemory,
    namespace: str,
    request: str,
    ordinal: int,
    pos: int,
    text: str,
    options: Json,
    audit: Json,
) -> None:
    """只从已授权原件读取，不使用评分证据。"""
    log = audit.setdefault("conditions", {"messages": []})
    record: Json = {"origin": pos}
    log["messages"].append(record)
    writer = local_condition_writer(CHAT)
    if options.get("semantic_conditions") == "scan":
        try:
            result = extract(text, writer)
            record["scan"] = {
                "facts": len(result.facts),
                "links": len(result.links),
                "issues": list(result.issues),
            }
        except CodingMemoryValidationError:
            record["scan"] = "invalid"
    if options.get("adaptive_schema", "off") != "off":
        schema = AdaptiveSchema(memory, namespace, "comparison")
        try:
            rows = schema.discover(request, _generate, ordinal=ordinal)
            record["fields"] = [
                {k: r[k] for k in ("name", "kind", "role", "state", "subject", "value", "quote")}
                for r in rows
            ]
        except CodingMemoryValidationError:
            record.update(fields=[], rejected=True)
    if options.get("domain_revision") == "proposal":
        try:
            change = memory.conditions(namespace, "comparison").extract(
                text, source=f"{request}:{ordinal}", complete=writer
            )
            record["proposal"] = {
                "intent": change.intent,
                "subject": change.subject,
                "attribute": change.attribute,
                "committed": False,
            }
        except CodingMemoryValidationError:
            record["proposal"] = "invalid"


def rank(query: str, origins: list[int | None], texts: list[str], audit: Json) -> list[int]:
    """按查询与字段名、对象及值的双字交集稳定排序，仅提升有原文支撑的命中。"""

    def pairs(s: str) -> set[str]:
        return {s[i : i + 2].casefold() for i in range(len(s) - 1)}

    wanted = pairs(query)
    log = audit.setdefault("conditions", {"messages": []})
    scores = []
    for origin, text in zip(origins, texts, strict=True):
        matched = set()
        for msg in log["messages"]:
            if msg["origin"] != origin:
                continue
            for field in msg.get("fields", []):
                if field["state"] == "bound" and field["quote"] in text:
                    for key in ("name", "subject", "value"):
                        matched.update(wanted & pairs(field[key]))
        scores.append(len(matched))
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    log.update(scores=scores, changed=order != list(range(len(scores))))
    return order
