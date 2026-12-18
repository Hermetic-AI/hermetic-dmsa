"""E 批冻结生成器。控制台从子项目根用 python -B 执行，仅写入同目录。"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

from material import BANK
from questions import Record, pair

from benchmarks.memory_api.factors import single_factor
from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import CaseGold, CaseSpec, match_gold, parse_case, parse_case_gold

BASE = Path(__file__).resolve().parent
RUBRIC = "f27730e019b53ea0e69848e3d0bc1773b60f7073dd8db9e35f6ef61be19fa2a9"


def sha(blob: bytes) -> str:
    """按实际落盘字节计算摘要。"""
    return hashlib.sha256(blob).hexdigest()


def check(case: CaseSpec, key: CaseGold, count: Counter[str]) -> None:
    """穷举整条交付，核验必要、禁止和限制原件。"""
    factor = single_factor(case.left, case.right)
    assert factor["single"]
    assert factor["factor"] != "identical"
    count[factor["factor"]] += 1
    both = []
    for sn in ("left", "right"):
        side = case.left if sn == "left" else case.right
        gold = key.left if sn == "left" else key.right
        notes = [w["messages"][0]["content"] for w in side.adds]
        assert all(n[0].isalpha() and "\n" not in n for n in notes)
        assert all(x not in y for i, x in enumerate(notes) for h, y in enumerate(notes) if i != h)
        wanted: dict[str, list[Record]] = {}
        for q in side.searches:
            pid, req = q["probe_id"], q["request"]
            rule = gold.probes[pid]
            essential = [r[0] for r in rule.required]
            needed = [{"content": n} for n in essential]
            count[rule.view] += 1
            count["empty"] += rule.allow_empty
            count["multi"] += len(essential) > 1
            count["limits"] += len(rule.limit_tokens)
            assert rule.view == ("historical" if "known_at_revision" in req else "current")
            assert rule.allow_empty == (len(essential) == 0)
            assert len(essential) <= req["top_k"]
            banned = rule.forbidden_current + rule.forbidden_scoped + rule.forbidden_foreign
            assert Counter(notes) == Counter(essential + list(banned))
            assert all(n in notes[: req.get("known_at_revision")] for n in essential)
            assert not any(n in req["query"] for n in notes)
            for size in range(len(notes) + 1):
                for subset in combinations(notes, size):
                    trial = [{"content": s} for s in subset]
                    verdict = judge_probe(case.case_id, sn, pid, trial, rule)
                    assert verdict.passed == (list(subset) == essential), (
                        case.case_id,
                        sn,
                        pid,
                        verdict,
                    )
                    count["subset_checks"] += 1
            for i in range(len(needed)):
                trial = needed[:i] + needed[i + 1 :]
                assert not judge_probe(case.case_id, sn, pid, trial, rule).passed
                count["removed_required"] += 1
            for n in banned:
                extra = [*needed, {"content": n}]
                assert not judge_probe(case.case_id, sn, pid, extra, rule).passed
                count["added_forbidden"] += 1
            for token in rule.limit_tokens:
                trial = [{"content": n.replace(token, "")} for n in essential]
                verdict = judge_probe(case.case_id, sn, pid, trial, rule)
                assert not verdict.passed
                assert token in verdict.limit_missing
            wanted[pid] = needed
        both.append(wanted)
    assert judge_case(case, key, both[0], both[1]).passed
    count["pairs"] += 1


def encode(items: list[Record]) -> bytes:
    """按稳定顺序编码一份 UTF-8 输入。"""
    return "".join(
        json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n" for v in items
    ).encode()


def main() -> None:
    """所有断言通过后同时存档，两份原件禁止覆盖。"""
    assert sha((BASE.parent / "rubric.md").read_bytes()) == RUBRIC
    assert len(BANK) == 120
    raw = [pair(i) for i in range(120)]
    items = [r for r, _ in raw]
    keys = [g for _, g in raw]
    cases = [parse_case(r, "case") for r in items]
    gold = {k.case_id: k for k in (parse_case_gold(g, "gold") for g in keys)}
    match_gold(cases, gold)
    counts: Counter[str] = Counter()
    langs: Counter[tuple[str, bool]] = Counter()
    for c in cases:
        langs[
            c.family,
            any("\u4e00" <= ch <= "\u9fff" for ch in c.left.searches[0]["request"]["query"]),
        ] += 1
        check(c, gold[c.case_id], counts)
    assert len(langs) == 24
    assert set(langs.values()) == {5}
    assert counts["historical"] >= 40
    assert counts["empty"] >= 30
    assert counts["multi"] >= 40
    files = {"cases.jsonl": encode(items), "gold.jsonl": encode(keys)}
    scripts = {
        f: sha((BASE / f).read_bytes()) for f in ("author.py", "questions.py", "material.py")
    }
    signed = {
        "batch": "E",
        "signer": "/root/verify_author",
        "role": "author",
        "status": "signed",
        "official_score": None,
        "rubric_sha256": RUBRIC,
        "scripts_sha256": scripts,
        "cases_sha256": sha(files["cases.jsonl"]),
        "gold_sha256": sha(files["gold.jsonl"]),
        "checks": dict(counts),
        "families": 12,
        "zh_pairs": 60,
        "en_pairs": 60,
        "method": "独立编写。冻结解析器校验后逐点穷举所有原件组合，"
        "删除每条必要原件、添加每条禁项并逐项移除限制，"
        "核对整对关系。未调用产品或读取复核答案。",
    }
    files["author.json"] = (json.dumps(signed, ensure_ascii=False, indent=2) + "\n").encode()
    for name, data in files.items():
        path = BASE / name
        assert not path.exists() or path.read_bytes() == data
    if "--check" in sys.argv:
        return
    for name, data in files.items():
        path = BASE / name
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(data)
        assert path.read_bytes() == data


if __name__ == "__main__":
    main()
