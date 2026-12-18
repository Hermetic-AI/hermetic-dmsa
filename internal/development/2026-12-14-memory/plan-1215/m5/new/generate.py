"""仅编译手写题目和预期，不访问产品、其他题库或回放记录。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.memory_api import (
    CaseGold,
    CaseSpec,
    MemoryApiCaseError,
    ProbeGold,
    SideGold,
    SideSpec,
)
from benchmarks.memory_api.factors import single_factor
from benchmarks.memory_api.spec import load_cases, load_gold, match_gold

ROOT = Path(__file__).resolve().parent
# 关系、唯一操作、研究方向。检索侧永远不接收这些评测元数据。
DESIGN = {
    "preference": ("change", "query_context", ("01",)),
    "delegation": ("change", "assigned_role", ("01", "03")),
    "denomination": ("invariance", "other_amount", ("01", "04")),
    "assemble": ("invariance", "write_order", ("03",)),
    "revision": ("history", "new_revision", ("05",)),
    "budget": ("invariance", "top_k", ("03",)),
    "translation": ("invariance", "query_language", ("02",)),
    "missing": ("support_added", "missing_fact", ("02",)),
    "isolation": ("invariance", "foreign_value", ("01",)),
    "qualifier": ("change", "operative_clause", ("04",)),
    "exception": ("change", "special_rule", ("01", "02")),
    "boundary": ("change", "eligibility_date", ("01",)),
}


def expect(
    *values: str,
    scope: tuple[str, ...] = (),
    old: tuple[str, ...] = (),
    foreign: tuple[str, ...] = (),
    limits: tuple[str, ...] = (),
    optional: tuple[str, ...] = (),
    historical: bool = False,
    empty: bool = False,
) -> ProbeGold:
    """每个必选词是独立证据，空档和历史都须显式指定。"""
    return ProbeGold(
        required=tuple((value,) for value in values),
        forbidden_scoped=scope,
        forbidden_current=old,
        forbidden_foreign=foreign,
        limit_tokens=limits,
        optional=tuple((value,) for value in optional),
        view="historical" if historical else "current",
        allow_empty=empty,
    )


def side(family: str, index: int, cells: list[str], right: bool) -> tuple[SideSpec, SideGold]:
    """按行取出左右两侧的原始证据、提问以及预先指定的判别词。"""
    query, *data = cells
    top_k = 1
    user, repo = "member", "studio"
    outsider = ("guest", repo) if index % 2 else (user, "annex")
    absent = ("visitor", repo) if index % 2 else (user, "loft")
    extra: dict[str, ProbeGold] = {}
    if family in {"preference", "boundary"}:
        x, y, one, two, a, b = data
        query = query.format(y if right else x)
        if family == "preference":
            query += "只给所问场景的记录。" if index <= 10 else " Only that context, please."
        sources = [one, two]
        target = expect(b, scope=(a,)) if right else expect(a, scope=(b,))
    elif family == "delegation":
        one, two, appointment, x, y, a, b = data
        query += (
            "只取我的委派原文和获授权的动作。"
            if index <= 10
            else " Quote just my assignment and the authorized action."
        )
        assigned = appointment.format(y if right else x)
        sources = [one, two, assigned]
        top_k = 2
        proof = assigned.rstrip("。.")
        opposite = appointment.format(x if right else y).rstrip("。.")
        target = expect(proof, b if right else a, scope=(a if right else b, opposite))
    elif family == "denomination":
        one, limit, amount, distractor, a, b = data
        sources = [one, distractor.format(b if right else a)]
        target = expect(amount, limits=tuple(limit.split("&")), scope=(b if right else a,))
    elif family == "assemble":
        one, two, a, b = data
        sources = [two, one] if right else [one, two]
        top_k = 2
        target = expect(a, b)
    elif family == "revision":
        one, update, a, b = data
        sources = [one, update] if right else [one]
        top_k = 2
        value, _, leak = b.partition("~")
        target = expect(value, old=(a,)) if right else expect(a, scope=(leak or value,))
        extra["record"] = expect(a, scope=(leak or value,), historical=True)
    elif family == "budget":
        one, two, three, main, a, b = data
        sources = [one, two, three]
        top_k = 3 if right else 1
        target = expect(main, optional=(a, b))
    elif family == "translation":
        english, one, two, a, b = data
        query = english if right else query
        sources = [one, two]
        target = expect(a, scope=(b,))
    elif family == "missing":
        one, support, a, b = data
        sources = [one, support] if right else [one]
        target = expect(b, scope=(a,)) if right else expect(scope=(a,), empty=True)
    elif family == "isolation":
        one, other, mine, a, b = data
        foreign = b if right else a
        sources = [one, other.format(foreign)]
        target = expect(mine, foreign=(a, b))
        extra["check"] = expect(foreign=(mine, a, b), empty=True)
        top_k = 2
    elif family == "qualifier":
        text, a, b = data
        sources = [text.format(b if right else a)]
        value = b if right else a
        target = expect(value, limits=(value,), scope=(a if right else b,))
    elif family == "exception":
        one, special, a, b = data
        sources = [one, special] if right else [one]
        target = expect(b, scope=(a,)) if right else expect(a, scope=(b,))
    else:
        raise MemoryApiCaseError(f"未定义题族 {family}")

    adds: list[dict[str, Any]] = []
    for n, source in enumerate(sources):
        owner, project = outsider if family == "isolation" and n else (user, repo)
        adds.append(
            {
                "request_id": f"r{n + 1}",
                "user_id": owner,
                "session_id": "s1" if owner == user and project == repo else "s2",
                "repo": project,
                "messages": [{"role": "user", "content": source}],
            }
        )
    probes = {"main": target, **extra}
    searches: list[dict[str, Any]] = []
    for key in probes:
        who, where = absent if key == "check" else (user, repo)
        request = {"query": query, "user_id": who, "repo": where, "top_k": top_k}
        if key == "record":
            request["known_at_revision"] = 1
        searches.append({"probe_id": key, "request": request})
    return SideSpec(tuple(adds), tuple(searches)), SideGold(probes)


def pairs() -> Iterator[tuple[CaseSpec, CaseGold]]:
    """一行一个独立事件，固定编号并核对每节条数。"""
    blocks = ROOT.joinpath("items.md").read_text("utf8").split("## ")[1:]
    if [block.splitlines()[0] for block in blocks] != list(DESIGN):
        raise MemoryApiCaseError("题族或顺序发生变化")
    for i, block in enumerate(blocks, 1):
        family, *lines = block.strip().splitlines()
        if len(lines) != 20:
            raise MemoryApiCaseError(f"{family} 必须有 20 对")
        relation, variable, directions = DESIGN[family]
        for j, line in enumerate(lines, 1):
            name = f"m5n-{i:02}-{j:02}"
            cells = line.split("|")
            left, before = side(family, j, cells, False)
            right, after = side(family, j, cells, True)
            case = CaseSpec(name, family, relation, variable, left, right, directions)
            diff = single_factor(left, right)
            if not diff["single"] or diff["factor"] == "identical":
                raise MemoryApiCaseError(f"{name} 未通过单因素检查")
            yield case, CaseGold(name, relation, before, after)


def write_rows(filename: str, rows: tuple[CaseSpec | CaseGold, ...]) -> None:
    """稳定输出 UTF-8 无 BOM、换行符为 LF 的 JSONL。"""
    payload = "".join(
        json.dumps(asdict(item), ensure_ascii=False, separators=(",", ":")) + "\n" for item in rows
    )
    ROOT.joinpath(filename).write_bytes(payload.encode("utf8"))


def main() -> None:
    """编译并用评测端的公开数据协议回读文件。"""
    cases, gold = zip(*pairs(), strict=True)
    write_rows("cases.jsonl", cases)
    write_rows("gold.jsonl", gold)
    parsed = load_cases(ROOT / "cases.jsonl")
    answers = load_gold(ROOT / "gold.jsonl")
    match_gold(parsed, answers)
    if list(cases) != parsed or list(gold) != list(answers.values()):
        raise MemoryApiCaseError("数据未能无损回读")


if __name__ == "__main__":
    main()
