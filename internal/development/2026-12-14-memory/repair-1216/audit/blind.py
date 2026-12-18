"""盲审记录。只从题面挑原文证据，既不读取答案也不调用记忆系统。"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from controls import Checks
from structure import checksum, inspect_cases

from benchmarks.memory_api.spec import CaseSpec, SideSpec

HERE = Path(__file__).resolve().parent
PAPER = HERE.parent / "fresh" / "cases.jsonl"

# 由两侧题面的对象、金额、条件人工核定，与出题脚本无关。
SUBJECTS = (
    "初级班",
    "助教",
    "布鞋",
    "午餐",
    "轮渡",
    "interns",
    "parents",
    "plums",
    "visitors",
    "students",
    "提高班",
    "学徒",
    "皮鞋",
    "晚餐",
    "公交",
    "scholars",
    "juniors",
    "pears",
    "locals",
    "adults",
)
DATE = re.compile(r"\d{4}-\d\d-\d\d")


@dataclass(frozen=True)
class Expectation:
    """一条搜索的应答原文、可选附证、不得混入的原文及查询视角。"""

    case_id: str
    side: str
    probe: str
    required: list[str]
    optional: list[str]
    excluded: list[str]
    foreign: list[str]
    historical: bool


def texts(side: SideSpec) -> list[str]:
    """读取本批题目中每个写入的唯一一条消息。"""
    return [add["messages"][0]["content"] for add in side.adds]


def dated(family: str, docs: list[str], valid_at: str) -> list[str]:
    """按生效日及包含末日的条款独立选择适用记录，不依赖写入先后。"""
    day = date.fromisoformat(valid_at)
    dates = {s: date.fromisoformat(m[0]) for s in docs if (m := DATE.search(s))}
    if family == "effective_day":
        latest = max(d for d in dates.values() if d <= day)
        return [s for s, d in dates.items() if d == latest]
    return [
        s
        for s, d in dates.items()
        if (("含当日" in s or "inclusive" in s) and day <= d)
        or (("接替" in s or "take over" in s) and day >= d)
    ]


def predict(case: CaseSpec, name: str, index: int) -> Expectation:
    """从所问主体、修订号、日期及授权对象推定答案。"""
    side, other = (case.left, case.right) if name == "left" else (case.right, case.left)
    search = side.searches[index]
    request = search["request"]
    query = request["query"]
    revision = request.get("known_at_revision")
    docs = texts(side)
    family = case.family
    optional: list[str] = []
    foreign = [
        msg
        for msg, add in zip(docs, side.adds, strict=True)
        if add["user_id"] != request["user_id"]
    ]
    candidates = list(dict.fromkeys(docs + texts(other)))
    if family in {"revision_tail", "revision_middle"}:
        visible = docs[:revision]
        current = [s for s in visible if s.startswith(("主场", "Main event"))]
        chosen = current[-1:]
        # 对面未写入本侧的中间版本不会在本侧产生不合时宜的现状。
        if family == "revision_middle" and revision is None:
            candidates = docs
    elif family in {"effective_day", "expiry_day"}:
        chosen = dated(family, docs, request["valid_at"])
    elif family == "reference_exception":
        chosen = [s for s in docs if "除外" in s or "except" in s]
        optional = [s for s in docs if "发布" in s or "issued by" in s]
        candidates = docs
    elif family == "branch_filter":
        (category,) = (label for label in SUBJECTS if label in query)
        chosen = [s for s in docs if category in s]
    elif family == "relay_scope":
        chosen = docs[-2:]
    elif family in {"grant_actor", "withdrawal", "rate_unit"}:
        # 首版逐题读过，此三族干扰项先给，最后一条是对应业务的最新决定。
        chosen = docs[-1:]
    else:
        assert family in {"other_owner", "missing_fact"}
        chosen = [s for s in docs if s not in foreign and matches_object(s, query)]
        candidates = docs
    excluded = [s for s in candidates if s not in chosen + optional + foreign]
    assert len(chosen) == (2 if family == "relay_scope" else 1) or (
        family in {"other_owner", "missing_fact"} and name == "left" and not chosen
    )
    return Expectation(
        case.case_id,
        name,
        search["probe_id"],
        chosen,
        optional,
        excluded,
        foreign,
        revision is not None,
    )


def matches_object(statement: str, query: str) -> bool:
    """检查物件和处置行为同属提问者。"""
    if "捐赠" in statement:
        return statement.split("我的")[1].split("，")[0] in query
    if "外借" in statement:
        return statement[2:-4] in query
    return ("donate" in statement or "loans" in statement) and statement.split()[-1] in query


def generate(cases: list[CaseSpec]) -> list[Expectation]:
    """逐题逐侧列出独立判断。"""
    return [
        predict(case, name, i)
        for case in cases
        for name, side in (("left", case.left), ("right", case.right))
        for i in range(len(side.searches))
    ]


def serialize(rows: list[Expectation]) -> bytes:
    """以固定的 UTF-8 换行方式封存判断。"""
    return "".join(json.dumps(asdict(row), ensure_ascii=False) + "\n" for row in rows).encode()


if __name__ == "__main__":
    checks = Checks()
    cases, _ = inspect_cases(PAPER, checks)
    assert not checks.failures, checks.failures
    out = HERE / "blind.jsonl"
    with out.open("xb") as binary:
        binary.write(serialize(generate(cases)))
    with (HERE / "blind.sha256").open("x", encoding="utf8", newline="\n") as stream:
        for path in (PAPER, Path(__file__), out):
            stream.write(f"{checksum(path)}  {path.name}\n")
