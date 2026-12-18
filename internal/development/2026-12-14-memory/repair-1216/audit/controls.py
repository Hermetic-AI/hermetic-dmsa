"""纯评测端的正负对照，不连接记忆服务，不读系统输出。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold
from benchmarks.memory_api.verdicts import ProbeVerdict

Hits = list[dict[str, Any]]
Answers = dict[str, Hits]


def display(value: str, probe_id: str) -> str:
    """按判定协议给纯数字补上单位。"""
    if value.isdecimal():
        if probe_id == "p_limit":
            return value + "元"
        if probe_id == "p_appt" or 1 <= int(value) <= 31:
            return value + "日"
    return value


def answer(values: list[str], probe_id: str) -> Hits:
    """把各条依据放在独立的分句中，避免一种措辞修饰其他值。"""
    if not values:
        return []
    return [{"content": "。".join(display(item, probe_id) for item in values)}]


@dataclass
class Checks:
    """按对照类型计数并逐项保留失败位置。"""

    totals: Counter[str] = field(default_factory=Counter)
    failures: list[dict[str, str]] = field(default_factory=list)

    def check(self, name: str, where: str, ok: bool, detail: str = "") -> None:
        """汇总一次断言及其错误明细。"""
        self.totals[name] += 1
        if not ok:
            self.failures.append({"check": name, "where": where, "detail": detail})

    def point(self, cid: str, side: str, pid: str, gold: ProbeGold) -> Hits:
        """从独立预期构造齐证、缺证、含糊、污染、错误及空数组对照。"""
        loc = f"{cid}/{side}/{pid}"

        def score(hits: Hits | None) -> ProbeVerdict:
            return judge_probe(cid, side, pid, hits, gold)

        terms = [group[0] for group in gold.required] + list(gold.limit_tokens)
        good = answer(terms, pid)
        result = score(good)
        self.check("positive", loc, result.passed, str(result.reasons))
        self.check("missing_response", loc, score(None).verdict == "missing")
        broken = judge_probe(cid, side, pid, good, gold, error="中断")
        self.check("error_response", loc, broken.verdict == "error")
        self.check("unrelated", loc, score([{"content": "无关文字"}]).verdict == "fail")
        self.check("blank_hit", loc, score([{"content": ""}]).verdict == "fail")
        if gold.allow_empty:
            self.check("explicit_empty", loc, score([]).verdict == "empty_allowed")
        else:
            self.check("empty_rejected", loc, score([]).verdict == "fail")
        for i, term in enumerate(terms):
            reduced = terms[:i] + terms[i + 1 :]
            rejected = score(answer(reduced, pid))
            key = "drop_group" if i < len(gold.required) else "drop_limit"
            self.check(key, loc, rejected.verdict == "fail", term)
            if i >= len(gold.required):
                continue
            for variant in gold.required[i][1:]:
                self.check("alias", loc, score(answer([*reduced, variant], pid)).passed, variant)
            disputed = answer([*reduced, "[有争议]" + display(term, pid)], pid)
            self.check("disputed", loc, not score(disputed).passed, term)
            historical = answer([*reduced, "仅历史 " + display(term, pid)], pid)
            self.check(
                "history", loc, score(historical).passed == (gold.view == "historical"), term
            )
        if gold.optional:
            extra = [group[0] for group in gold.optional]
            optional = score(answer(terms + extra, pid))
            ok = optional.passed and len(optional.optional_satisfied) == len(extra)
            self.check("optional", loc, ok, str(extra))
        for kind, banned, key in (
            ("current", gold.forbidden_current, "stale_leaks"),
            ("scoped", gold.forbidden_scoped, "scope_violations"),
            ("foreign", gold.forbidden_foreign, "foreign_leaks"),
        ):
            for value in banned:
                leak = score(answer([*terms, value], pid))
                ok = leak.verdict == "fail" and value in getattr(leak, key)
                self.check("inject_" + kind, loc, ok, value)
                if kind != "current":
                    masked = answer([*terms, "仅历史 " + display(value, pid)], pid)
                    self.check("historical_" + kind, loc, score(masked).verdict == "fail", value)
        return good

    def pair(self, case: CaseSpec, gold: CaseGold) -> None:
        """验证整对题目可解，且遗漏任意观测点均不得过关。"""
        left, right = (
            {pid: self.point(case.case_id, side, pid, rule) for pid, rule in probes.items()}
            for side, probes in (("left", gold.left.probes), ("right", gold.right.probes))
        )
        result = judge_case(case, gold, left, right)
        self.check("pair", case.case_id, result.passed, str(result.reasons))
        for name, values in (("left", left), ("right", right)):
            for pid in list(values):
                saved = values.pop(pid)
                partial = judge_case(case, gold, left, right)
                self.check("omit_point", f"{case.case_id}/{name}/{pid}", not partial.passed)
                values[pid] = saved
