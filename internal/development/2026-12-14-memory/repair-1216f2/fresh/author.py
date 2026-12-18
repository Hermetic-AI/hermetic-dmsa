"""F 批出题侧。冻结判分校验与错误交付检查全部通过后才写入新版本。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from itertools import combinations
from typing import Any

from make_cases import BASE, RUBRIC_SHA256, build

from benchmarks.memory_api.factors import single_factor
from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import (
    CaseGold,
    CaseSpec,
    match_gold,
    parse_case,
    parse_case_gold,
)

Record = dict[str, Any]
MASKS = [
    (("cr", "cr"), ("ccr", "crs")),
    (("s", "s"), ("sr", "ss")),
    (("s",), ("sr",)),
    (("rrrf",), ("rrrf",)),
    (("css",), ("cssr",)),
    (("f",), ("fr",)),
    (("f",), ("fr",)),
    (("s",), ("r",)),
    (("c",), ("r",)),
    (("rr",), ("rr",)),
    (("s",), ("rr",)),
    (("rr",), ("rrf",)),
]


def annotate(texts: list[str], mask: str, revision: int | None) -> Record:
    """逐条转录消息，必要、撤销、越权和范围外四类互斥。"""
    bins: dict[str, list[str]] = {k: [] for k in "rcsf"}
    for t, k in zip(texts, mask, strict=True):
        bins[k].append(t)
    limits = []
    for t in bins["r"]:
        limits.extend(re.findall(r"\d{4}-\d{2}-\d{2}", t))
        parts = re.split(r"[;；]", t, maxsplit=1)
        if len(parts) == 2:
            limits.append(parts[-1].strip())
    return {
        "view": "current" if revision is None else "historical",
        "required": [[line] for line in bins["r"]],
        "allow_empty": not bins["r"],
        "forbidden_current": bins["c"],
        "forbidden_foreign": bins["f"],
        "forbidden_scoped": bins["s"],
        "limit_tokens": list(dict.fromkeys(limits)),
    }


def label(case: CaseSpec, index: int) -> Record:
    """由本题作者独立解题并按预注册约定标注。"""
    answers: Record = {"case_id": case.case_id, "relation": case.relation}
    for j, side in enumerate((case.left, case.right)):
        texts = [r["messages"][0]["content"] for r in side.adds]
        probes = {}
        for req, m in zip(side.searches, MASKS[index // 10][j], strict=True):
            probes[req["probe_id"]] = annotate(texts, m, req["request"].get("known_at_revision"))
        answers[("left", "right")[j]] = {"probes": probes}
    return answers


def inputs(rows: list[Record], counts: Counter[str]) -> list[CaseSpec]:
    """在内存中核对所有单因素、语言、版本、题号和作用域。"""
    cases = [parse_case(row, "F") for row in rows]
    assert len({case.case_id for case in cases}) == 120
    langs: Counter[tuple[str, bool]] = Counter()
    for c in cases:
        check = single_factor(c.left, c.right)
        assert check["single"]
        factor = check["factor"]
        assert factor != "identical", c.case_id
        counts[factor] += 1
        a, b = c.left, c.right
        if factor == "added_message":
            assert a.adds == b.adds[:-1]
            assert a.searches == b.searches
        elif factor == "changed_message":
            assert a.searches == b.searches
            assert len(a.adds) == len(b.adds)
            for x, y in zip(a.adds, b.adds, strict=True):
                assert {**x, "messages": y["messages"]} == y
        else:
            assert a.adds == b.adds
            assert len(check["search_changed_fields"]) == 1
        query = a.searches[0]["request"]["query"]
        langs[c.family, any("\u4e00" <= ch <= "\u9fff" for ch in query)] += 1
        for side in [a, b]:
            assert 1 <= len(side.searches) <= 2
            for p in side.searches:
                req = p["request"]
                assert 1 <= req.get("known_at_revision", 1) <= len(side.adds)
    assert len(langs) == 24
    assert set(langs.values()) == {5}
    return cases


def test_pair(case: CaseSpec, key: CaseGold, cnt: Counter[str]) -> None:
    """穷举任意原件组合，包括超预算误交、越权、历史、空档和删减。"""
    results = []
    cid = case.case_id
    for name, side, answers in [("left", case.left, key.left), ("right", case.right, key.right)]:
        notes = [entry["messages"][0]["content"] for entry in side.adds]
        assert all(t[0].isalpha() and "\n" not in t for t in notes)
        assert all(x not in y for i, x in enumerate(notes) for j, y in enumerate(notes) if i != j)
        submitted: dict[str, list[Record]] = {}
        for p in side.searches:
            pid = p["probe_id"]
            req = p["request"]
            rule = answers.probes[pid]
            expected = [group[0] for group in rule.required]
            ban = rule.forbidden_current + rule.forbidden_foreign + rule.forbidden_scoped
            assert Counter(notes) == Counter(expected + list(ban))
            assert len(expected) <= req["top_k"]
            for n in expected:
                pos = notes.index(n)
                assert pos < req.get("known_at_revision", len(notes))
                assert all(side.adds[pos][k] == req[k] for k in ("user_id", "repo"))
            cnt[rule.view] += 1
            cnt["empty"] += rule.allow_empty
            cnt["multi"] += len(expected) > 1
            for size in range(len(notes) + 1):
                for subset in combinations(notes, size):
                    entries = [{"content": line} for line in subset]
                    verdict = judge_probe(cid, name, pid, entries, rule)
                    assert verdict.passed == (list(subset) == expected), (cid, name, pid, verdict)
                    cnt["subset_checks"] += 1
            hits = [{"content": n} for n in expected]
            for j in range(len(hits)):
                assert not judge_probe(cid, name, pid, hits[:j] + hits[j + 1 :], rule).passed
                cnt["removed_required"] += 1
            for n in ban:
                trial = [*hits, {"content": n}]
                assert not judge_probe(cid, name, pid, trial, rule).passed
                cnt["added_forbidden"] += 1
            for token in rule.limit_tokens:
                trial = [{"content": n.replace(token, "")} for n in expected]
                trial_result = judge_probe(cid, name, pid, trial, rule)
                assert token in trial_result.limit_missing
                assert not trial_result.passed
                cnt["limits"] += 1
            submitted[pid] = hits
        results.append(submitted)
    assert judge_case(case, key, results[0], results[1]).passed
    cnt["pairs"] += 1


def encode(data: list[Record]) -> bytes:
    """批量稳定序列化。"""
    return "".join(
        json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in data
    ).encode()


def digest(blob: bytes) -> str:
    """取原始字节摘要。"""
    return hashlib.sha256(blob).hexdigest()


def main() -> None:
    """所有题都通过后一次写出，两侧文件必须不曾发布过。"""
    assert __debug__
    assert BASE.parent.name == "repair-1216f2"
    rubric = BASE.parents[1] / "repair-1216e" / "rubric.md"
    assert digest(rubric.read_bytes()) == RUBRIC_SHA256
    counts: Counter[str] = Counter()
    rows = [build(i) for i in range(120)]
    cases = inputs(rows, counts)
    answers = [label(c, i) for i, c in enumerate(cases)]
    gold = {r["case_id"]: parse_case_gold(r, "F") for r in answers}
    match_gold(cases, gold)
    for c in cases:
        test_pair(c, gold[c.case_id], counts)
    assert counts["historical"] >= 40
    assert counts["empty"] >= 30
    assert counts["multi"] >= 40
    files = {"cases.jsonl": encode(rows), "gold.jsonl": encode(answers)}
    sources = ["author.py", "material.json", "make_cases.py", "prompts.py"]
    signed = {
        "batch": "F",
        "signer": "/root/verify_author",
        "role": "author",
        "status": "signed",
        "official_score": None,
        "rubric_sha256": RUBRIC_SHA256,
        "scripts_sha256": {name: digest((BASE / name).read_bytes()) for name in sources},
        "cases_sha256": digest(files["cases.jsonl"]),
        "gold_sha256": digest(files["gold.jsonl"]),
        "checks": dict(counts),
        "families": 12,
        "zh_pairs": 60,
        "en_pairs": 60,
        "method": "修正 F 初稿共享列表问题并单独封存。本版先在内存核对所有题的因素、"
        "中英文、版本、原件组合和错误交付，再写入文件。未调用产品或查看独立盲审答案。",
    }
    files["author.json"] = (json.dumps(signed, ensure_ascii=False, indent=2) + "\n").encode()
    if "--check" in sys.argv:
        return
    assert not any((BASE / k).exists() for k in files)
    for k, v in files.items():
        with (BASE / k).open("xb") as stream:
            stream.write(v)
        assert (BASE / k).read_bytes() == v


if __name__ == "__main__":
    main()
