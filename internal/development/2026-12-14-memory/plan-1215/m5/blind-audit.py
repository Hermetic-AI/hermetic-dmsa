"""对比逐题盲推表、复核请求和隔离纯裁判，仅使用题面原文及合成对照。"""

from __future__ import annotations

import hashlib
import json
import logging
import runpy
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
NEW = ROOT / "new"
ORIGINAL = "a0476fe22c2afb69f4312c652c7dcd7ab99b01aeba394d9ee27869131fa54f10"
APPROVED = (
    "dce2a4d09e544a62e1a9ff352cdae3a367c57c69262dd937e007241b2a377c6c",
    "b58afc91fdbcaa51e7883fdf7a423572613d19dc5e4d7f525fea660640e52039",
)
FAMILIES = [
    "preference",
    "delegation",
    "denomination",
    "assemble",
    "revision",
    "budget",
    "translation",
    "missing",
    "isolation",
    "qualifier",
    "exception",
    "boundary",
]
VARIABLES = [
    "query_context",
    "assigned_role",
    "other_amount",
    "write_order",
    "new_revision",
    "top_k",
    "query_language",
    "missing_fact",
    "foreign_value",
    "operative_clause",
    "special_rule",
    "eligibility_date",
]
RELATIONS = [
    "change",
    "change",
    "invariance",
    "invariance",
    "history",
    "invariance",
    "invariance",
    "support_added",
    "invariance",
    "change",
    "change",
    "change",
]
# 首轮审查后接受的三个原文扩展，以及作者明确改写的主入口。
REFINEMENTS = {
    "04-20": (0, "stay in lockers"),
    "11-09": (0, "刷工卡"),
    "11-13": (0, "main entrance"),
    "12-05": (1, "体积计费"),
}
UNITS = {"03-04": "180元", "03-05": "450元", "03-08": "680元", "03-10": "32人", "03-11": "42 euros"}
Hits = list[dict[str, str]]


def _expectations() -> dict[str, list[str]]:
    """保留第一次看到金标前的答案，后续变更显式记录。"""
    raw = (ROOT / "blind-expected.txt").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == ORIGINAL
    guesses = {line[:5]: line[6:].split("|") for line in raw.decode().splitlines()}
    assert set(guesses) == {f"{f:02}-{i:02}" for f in range(1, 13) for i in range(1, 21)}
    for key, (index, value) in REFINEMENTS.items():
        guesses[key][index] = value
    return guesses


def _inputs(row: dict[str, Any], key: str, f: int, values: list[str]) -> list[list[str]]:
    """逐字段核对真实请求的元数据、单一干预与无记录的访问者。"""
    assert set(row) == {"case_id", "left", "right", "relation", "family", "variable", "directions"}
    assert row["family"] == FAMILIES[f - 1]
    assert row["variable"] == VARIABLES[f - 1]
    assert row["relation"] == RELATIONS[f - 1]
    foreign = ("guest", "studio") if int(key[-2:]) % 2 else ("member", "annex")
    visitor = ("visitor", "studio") if int(key[-2:]) % 2 else ("member", "loft")
    texts: list[list[str]] = [[], []]
    queries: list[str] = []
    for i, name in enumerate(("left", "right")):
        data = row[name]
        assert set(data) == {"adds", "searches"}
        for j, add in enumerate(data["adds"]):
            outsider = f == 9 and j == 1
            user, repo = foreign if outsider else ("member", "studio")
            content = add["messages"][0]["content"]
            assert add == {
                "request_id": f"r{j + 1}",
                "session_id": "s2" if outsider else "s1",
                "user_id": user,
                "repo": repo,
                "messages": [{"role": "user", "content": content}],
            }
            texts[i].append(content)
        query = data["searches"][0]["request"]["query"]
        queries.append(query)
        assert not any(v.casefold() in query.casefold() for v in values), key
        size = 2 if f in (2, 4, 5, 9) else 3 if f == 6 and i else 1
        req = {"query": query, "user_id": "member", "repo": "studio", "top_k": size}
        searches = [{"probe_id": "main", "request": req}]
        if f == 5:
            searches.append({"probe_id": "record", "request": {**req, "known_at_revision": 1}})
        if f == 9:
            alt = {**req, "user_id": visitor[0], "repo": visitor[1]}
            searches.append({"probe_id": "check", "request": alt})
        assert data["searches"] == searches
    left, right = texts
    assert (queries[0] != queries[1]) == (f in (1, 7, 12))
    if f in (1, 6, 7, 12):
        assert left == right
    elif f in (5, 8, 11):
        assert len(left) == 1
        assert left == right[:-1]
    elif f == 4:
        assert len(left) == 2
        assert left == right[::-1]
    else:
        diff = [j for j, (a, b) in enumerate(zip(left, right, strict=True)) if a != b]
        assert diff == [{2: 2, 3: 1, 9: 1, 10: 0}[f]]
        j = diff[0]
        if f != 2:
            a, b = values[-2:]
            assert a in left[j]
            assert left[j].replace(a, b, 1) == right[j], key
    return texts


def _rule(
    key: str, f: int, v: list[str], texts: list[list[str]], i: int, probe: str
) -> dict[str, Any]:
    """依题族和手写答案独立派生各检索点的完整判定条件。"""
    required = [v[i]] if f in (1, 2, 5, 10, 11, 12) else [v[0]]
    limit = [v[i]] if f == 10 else []
    scope = [v[1 - i]] if f in (1, 2, 10, 11, 12) else []
    stale: list[str] = []
    foreign: list[str] = []
    if f == 2:
        required.append(texts[i][2].rstrip("。."))
        scope.append(texts[1 - i][2].rstrip("。."))
    elif f == 3:
        required = [UNITS.get(key, v[0])]
        scope = [v[2 + i]]
        limit = [v[1], v[0]] if key in UNITS else [v[1]]
    elif f == 4:
        required = v
    elif f == 5:
        if probe == "record" or not i:
            required = [v[0]]
            scope = ["boathouse" if key == "05-20" else v[1]]
        else:
            stale = [v[0]]
    elif f in (7, 8):
        scope = [v[1]]
        if f == 8 and not i:
            required = []
    elif f == 9:
        foreign = v if probe == "check" else v[1:]
        if probe == "check":
            required = []
    return {
        "required": [[x] for x in required],
        "optional": [[x] for x in v[1:]] if f == 6 else [],
        "forbidden_scoped": scope,
        "forbidden_current": stale,
        "forbidden_foreign": foreign,
        "allow_empty": not required,
        "limit_tokens": limit,
        "history_markers": [],
        "ambiguity_markers": [],
        "view": "historical" if probe == "record" else "current",
    }


def _controls(
    judge: Any,
    case: Any,
    gold: Any,
    i: int,
    probe: str,
    rule: dict[str, Any],
    texts: list[str],
    counts: Counter[str],
) -> Hits:
    """必须有原始证据能通过，删去必需证据或混入禁值则必须失败。"""
    cid = case.case_id
    side = ("left", "right")[i]
    target = getattr(gold, side).probes[probe]
    for name, values in rule.items():
        coded = json.loads(json.dumps(getattr(target, name)))
        if isinstance(values, list):
            assert sorted(values) == sorted(coded), (cid, side, probe, name, values, coded)
        else:
            assert values == coded, (cid, side, probe, name)
    required = [g[0] for g in rule["required"]]
    first_only = probe == "record" or case.family in ("isolation", "denomination")
    pool = texts[:1] if first_only else texts
    hits = [{"content": t} for t in pool if any(v in t for v in required)]
    query = next(s for s in getattr(case, side).searches if s["probe_id"] == probe)
    assert len(hits) <= query["request"]["top_k"], (cid, hits)
    assert len(hits) == len(required), (cid, hits, required)

    def check(data: Hits | None, should_pass: bool) -> None:
        """每个正例或反例都交给真实纯判定函数执行。"""
        verdict = judge.judge_probe(cid, side, probe, data, target)
        assert verdict.passed is should_pass, (cid, side, probe, data, verdict.reasons)
        counts["positive" if should_pass else "negative"] += 1

    check(hits, True)
    check(None, False)
    if not required:
        counts["empty"] += 1
        check([{"content": "无记录"}], False)
    for j in range(len(hits)):
        check(hits[:j] + hits[j + 1 :], False)
    for token in rule["limit_tokens"]:
        check([{"content": h["content"].replace(token, "")} for h in hits], False)
    for field in ("forbidden_scoped", "forbidden_foreign", "forbidden_current"):
        for bad in rule[field]:
            original = "\n".join(h["content"] for h in hits)
            check([{"content": original + "\n" + bad}], False)
            check([{"content": original + "\n以前 " + bad}], field == "forbidden_current")
    if cid[4:] in UNITS:
        check([{"content": rule["limit_tokens"][0] + " " + required[0]}], False)
    if case.family == "denomination":
        check([{"content": rule["limit_tokens"][0] + " " + texts[1]}], False)
    if cid.endswith("05-20") and i and probe == "main":
        check([{"content": "boathouse"}], False)
    if case.family == "budget":
        extras = [t for t in texts if {"content": t} not in hits]
        check([{"content": extras[0]}], False)
        if i:
            check(hits + [{"content": t} for t in extras], True)
    return hits


def _run() -> None:
    """先核对逐点标注，再按整对关系复判，全部通过才显示文件摘要。"""
    guesses = _expectations()
    spec, judge = runpy.run_path(str(ROOT / "blind-budget.py"))["_load_protocol"]()
    inputs = NEW / "cases.jsonl"
    labels = NEW / "gold.jsonl"
    blobs = [p.read_bytes() for p in (inputs, labels)]
    assert tuple(hashlib.sha256(blob).hexdigest() for blob in blobs) == APPROVED
    cases = spec.load_cases(inputs)
    gold = spec.load_gold(labels)
    spec.match_gold(cases, gold)
    assert len(cases) == len(guesses)
    counts: Counter[str] = Counter()
    for case, line in zip(cases, blobs[0].splitlines(), strict=True):
        key = case.case_id[4:]
        assert case.case_id == "m5n-" + key
        f = int(key[:2])
        v = guesses[key]
        texts = _inputs(json.loads(line), key, f, v)
        targets = gold[case.case_id]
        sides: list[dict[str, Hits]] = [{}, {}]
        for i, name in enumerate(("left", "right")):
            for probe in getattr(targets, name).probes:
                rule = _rule(key, f, v, texts, i, probe)
                sides[i][probe] = _controls(judge, case, targets, i, probe, rule, texts[i], counts)
        assert judge.judge_case(case, targets, *sides).passed, key
        assert not judge.judge_case(case, targets, {}, {}).passed
        counts["pairs"] += 1
    assert counts["empty"] == 60
    assert blobs == [p.read_bytes() for p in (inputs, labels)]
    logging.info("盲审复核 %s", dict(counts))
    for path, blob in zip((inputs, labels), blobs, strict=True):
        logging.info("%s %s", path.name, hashlib.sha256(blob).hexdigest())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _run()
