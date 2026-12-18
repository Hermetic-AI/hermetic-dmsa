"""反事实评测的输入数据结构与题库加载。

**输入与答案分离**是本模块的第一约束: ``cases.jsonl`` 只放「发给被测系统
的请求」, ``gold.jsonl`` 只放「评测端掌握的标准答案」。两者分开落盘,
回放器只读前者, 评分器才读后者。加载时的白名单校验保证标准答案无法混进请求。

请求侧的字段白名单与解析在 :mod:`benchmarks.memory_api.spec_requests`,
答案模型在 :mod:`benchmarks.memory_api.gold_models`, 答案解析在
:mod:`benchmarks.memory_api.spec_gold`。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError, MemoryApiGoldError
from benchmarks.memory_api.gold_models import (
    RELATION_CHANGE,
    RELATION_HISTORY,
    RELATION_INVARIANCE,
    RELATION_SUPPORT_ADDED,
    RELATIONS,
    CaseGold,
    ProbeGold,
    SideGold,
)
from benchmarks.memory_api.spec_gold import parse_case_gold, parse_side_gold
from benchmarks.memory_api.spec_requests import (
    ADD_KEYS,
    ANSWER_ONLY_KEYS,
    MESSAGE_KEYS,
    SEARCH_KEYS,
    parse_add,
    parse_search,
    require_mapping,
)


def digest(payload: Any) -> str:
    """对任意 JSON 可序列化对象取稳定摘要（用于输入摘要与重复运行比对）。"""
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf8")).hexdigest()


@dataclass(frozen=True)
class SideSpec:
    """一侧的全部请求: 先按顺序写入, 再按顺序检索。"""

    adds: tuple[dict[str, Any], ...]
    searches: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class CaseSpec:
    """一道反事实题: 左右两侧只差一个受控因素。

    Attributes:
        directions: 这道题针对哪些创新方向（01–05）; 用于按方向汇总结果。
    """

    case_id: str
    family: str
    relation: str
    variable: str
    left: SideSpec
    right: SideSpec
    directions: tuple[str, ...] = ()


def parse_side(raw: Any, where: str) -> SideSpec:
    """解析一侧的请求序列。"""
    payload = require_mapping(raw, where)
    adds = payload.get("adds")
    searches = payload.get("searches")
    if not isinstance(adds, list) or not adds:
        raise MemoryApiCaseError(f"{where}.adds must be a nonempty list")
    if not isinstance(searches, list) or not searches:
        raise MemoryApiCaseError(f"{where}.searches must be a nonempty list")
    parsed_adds = tuple(parse_add(item, f"{where}.adds[{i}]") for i, item in enumerate(adds))
    parsed_searches = tuple(
        parse_search(item, f"{where}.searches[{i}]") for i, item in enumerate(searches)
    )
    seen = [item["probe_id"] for item in parsed_searches]
    if len(set(seen)) != len(seen):
        raise MemoryApiCaseError(f"{where} has duplicated probe_id")
    request_ids = [item["request_id"] for item in parsed_adds]
    if len(set(request_ids)) != len(request_ids):
        raise MemoryApiCaseError(f"{where} has duplicated request_id")
    return SideSpec(adds=parsed_adds, searches=parsed_searches)


def parse_case(raw: Any, where: str) -> CaseSpec:
    """解析一道反事实题。"""
    payload = require_mapping(raw, where)
    case_id = payload.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise MemoryApiCaseError(f"{where}.case_id must be nonempty text")
    relation = payload.get("relation")
    if relation not in RELATIONS:
        raise MemoryApiCaseError(f"{where}.relation must be one of {list(RELATIONS)}")
    family = payload.get("family")
    variable = payload.get("variable")
    if not isinstance(family, str) or not family.strip():
        raise MemoryApiCaseError(f"{where}.family must be nonempty text")
    if not isinstance(variable, str) or not variable.strip():
        raise MemoryApiCaseError(f"{where}.variable must be nonempty text")
    directions = payload.get("directions", [])
    if not isinstance(directions, list) or any(
        not isinstance(item, str) or not item.strip() for item in directions
    ):
        raise MemoryApiCaseError(f"{where}.directions must be a list of nonempty text")
    left = parse_side(payload.get("left"), f"{where}.left")
    right = parse_side(payload.get("right"), f"{where}.right")
    return CaseSpec(
        case_id=case_id,
        family=family,
        relation=relation,
        variable=variable,
        left=left,
        right=right,
        directions=tuple(directions),
    )


def load_cases(path: Path) -> list[CaseSpec]:
    """读取题目文件（只含输入）。"""
    cases: list[CaseSpec] = []
    for index, line in enumerate(path.read_text(encoding="utf8").splitlines()):
        text = line.strip()
        if not text:
            continue
        raw = json.loads(text)
        cases.append(parse_case(raw, f"{path.name}[{index}]"))
    if not cases:
        raise MemoryApiCaseError(f"{path} contains no case")
    ids = [case.case_id for case in cases]
    if len(set(ids)) != len(ids):
        raise MemoryApiCaseError(f"{path} has duplicated case_id")
    return cases


def load_gold(path: Path) -> dict[str, CaseGold]:
    """读取答案文件（只含标准答案）。"""
    gold: dict[str, CaseGold] = {}
    for index, line in enumerate(path.read_text(encoding="utf8").splitlines()):
        text = line.strip()
        if not text:
            continue
        raw = json.loads(text)
        parsed = parse_case_gold(raw, f"{path.name}[{index}]")
        if parsed.case_id in gold:
            raise MemoryApiGoldError(f"{path} has duplicated case_id {parsed.case_id}")
        gold[parsed.case_id] = parsed
    if not gold:
        raise MemoryApiGoldError(f"{path} contains no gold entry")
    return gold


def match_gold(cases: list[CaseSpec], gold: dict[str, CaseGold]) -> None:
    """检查答案与题目一一对应, 且检索点编号一致。"""
    case_ids = {case.case_id for case in cases}
    missing = sorted(case_ids - set(gold))
    if missing:
        raise MemoryApiGoldError(f"gold missing cases: {missing}")
    extra = sorted(set(gold) - case_ids)
    if extra:
        raise MemoryApiGoldError(f"gold has unknown cases: {extra}")
    for case in cases:
        entry = gold[case.case_id]
        if entry.relation != case.relation:
            raise MemoryApiGoldError(f"{case.case_id} relation mismatch")
        for side_name, side, side_gold in (
            ("left", case.left, entry.left),
            ("right", case.right, entry.right),
        ):
            probe_ids = {item["probe_id"] for item in side.searches}
            gold_ids = set(side_gold.probes)
            if probe_ids != gold_ids:
                raise MemoryApiGoldError(
                    f"{case.case_id}.{side_name} probe mismatch: "
                    f"request={sorted(probe_ids)} gold={sorted(gold_ids)}"
                )


__all__ = [
    "ADD_KEYS",
    "ANSWER_ONLY_KEYS",
    "MESSAGE_KEYS",
    "RELATIONS",
    "RELATION_CHANGE",
    "RELATION_HISTORY",
    "RELATION_INVARIANCE",
    "RELATION_SUPPORT_ADDED",
    "SEARCH_KEYS",
    "CaseGold",
    "CaseSpec",
    "ProbeGold",
    "SideGold",
    "SideSpec",
    "digest",
    "load_cases",
    "load_gold",
    "match_gold",
    "parse_case",
    "parse_case_gold",
    "parse_side",
    "parse_side_gold",
]


def operation_plan(cases: list[CaseSpec]) -> list[dict[str, Any]]:
    """从冻结请求按实际执行顺序生成唯一操作清单。"""
    rows: list[dict[str, Any]] = []
    for case in cases:
        for name, side in (("left", case.left), ("right", case.right)):
            for op, items in (("add", side.adds), ("search", side.searches)):
                for index, item in enumerate(items):
                    key = "request_id" if op == "add" else "probe_id"
                    request = item if op == "add" else item["request"]
                    rows.append(
                        {
                            "case_id": case.case_id,
                            "side": name,
                            "op": op,
                            "index": index,
                            key: item[key],
                            "request_digest": digest(request),
                        }
                    )
    return rows


def valid_response(row: dict[str, Any]) -> bool:
    """按 HTTP 契约核实写入回执或完整检索响应。"""
    if row.get("status_code") != 200 or row.get("error", True) is not None:
        return False
    if row.get("op") == "add":
        req = row.get("request")
        if not isinstance(req, dict):
            return False
        expected = {
            "success": True,
            **{k: req.get(k, "") for k in ("request_id", "user_id", "session_id", "repo")},
        }
        return row.get("success") is True and row.get("response_digest") == digest(expected)
    hits = row.get("hits")
    return (
        row.get("op") == "search"
        and isinstance(hits, list)
        and row.get("hit_count") == len(hits)
        and all(isinstance(h, dict) and isinstance(h.get("content"), str) for h in hits)
        and row.get("response_digest") == digest({"data": hits})
    )
