"""公开预算题金额出现与标注角色的有限穷举。"""

from __future__ import annotations

from dataclasses import replace
from itertools import product
from typing import Any

from benchmarks.memory_api.judge import judge_case
from benchmarks.memory_api.relation import relation_ok
from benchmarks.memory_api.spec import CaseGold, CaseSpec, SideGold

Row = dict[str, Any]


def simulate(case: CaseSpec, gold: CaseGold) -> Row:
    """遍历全部金额出现模式，分别验证必要组、关系与成对通过。"""
    left, right = gold.left.probes["p_limit"], gold.right.probes["p_limit"]
    assert gold.relation == case.relation == "invariance"
    assert left.required == (("500",),)
    assert left.optional == (("650",),)
    assert right.required == left.required + left.optional
    assert not right.optional
    assert case.left.adds == case.right.adds
    assert [s.searches[0]["request"]["top_k"] for s in (case.left, case.right)] == [1, 5]
    texts = [x["messages"][0]["content"] for x in case.left.adds]

    def hits(mask: int) -> dict[str, list[Row]]:
        """一次命中可包含两个原句，避免短档超出一条。"""
        body = "\n".join(texts[i] for bit, i in ((1, 0), (2, 2)) if bit & mask)
        return {"p_limit": [{"content": body}] if body else []}

    table: list[Row] = []
    for a, b in product(range(4), repeat=2):
        v = judge_case(case, gold, hits(a), hits(b))
        x, y = v.probes
        ok, _ = relation_ok(gold.relation, [x], [y])
        assert (x.passed, y.passed) == (bool(a & 1), b == 3)
        assert bool(x.optional_satisfied) == bool(a & 2)
        assert (x.current_values, y.current_values) == (
            ("500",) if a & 1 else (),
            tuple(s for bit, s in ((1, "500"), (2, "650")) if b & bit),
        )
        assert not v.passed
        table.append(
            {
                "masks": [a, b],
                "side": [x.passed, y.passed],
                "relation": ok,
                "optional_left": x.optional_satisfied,
                "values": [x.current_values, y.current_values],
                "passed": v.passed,
            }
        )
    controls = []
    for label, g, a, b, want in [
        ("双方必需两组", replace(gold, left=gold.right), 3, 3, True),
        ("双方只必需默认", replace(gold, right=gold.left), 1, 1, True),
        ("双方必需两组但左缺特例", replace(gold, left=gold.right), 1, 3, False),
        ("关系相等但右缺特例", gold, 1, 1, False),
        ("原题两侧返回完全一样", gold, 3, 3, False),
        ("原题预算降级", gold, 1, 3, False),
    ]:
        verdict = judge_case(case, g, hits(a), hits(b))
        assert verdict.passed == want
        controls.append(
            {"name": label, "expected": want, "actual": verdict.passed, "reasons": verdict.reasons}
        )
    matrix = []

    def assign(spec: SideGold, modes: tuple[int, ...]) -> SideGold:
        """0 未标，1 可选，2 必需。只创建临时标注，不改原对象。"""

        def groups(code: int) -> tuple[tuple[str, ...], ...]:
            return tuple((v,) for v, m in zip(("500", "650"), modes, strict=True) if m == code)

        return SideGold(
            {"p_limit": replace(spec.probes["p_limit"], required=groups(2), optional=groups(1))}
        )

    for modes in product(range(3), repeat=4):
        trial = replace(
            gold, left=assign(gold.left, modes[:2]), right=assign(gold.right, modes[2:])
        )
        passed = 0
        for a, b in product(range(4), repeat=2):
            trial_v = judge_case(case, trial, hits(a), hits(b))
            passed += int(trial_v.passed)
        need_a = trial.left.probes["p_limit"].required
        need_b = trial.right.probes["p_limit"].required
        expected = 4 ** (2 - len(need_a)) if need_a and need_a == need_b else 0
        assert passed == expected, (modes, passed, expected)
        matrix.append({"roles": modes, "passing_pairs": passed})
    return {
        "role_grid": matrix,
        "table": table,
        "controls": controls,
        "side_both": sum(all(r["side"]) for r in table),
        "relation_only": sum(r["relation"] for r in table),
        "pair": sum(r["passed"] for r in table),
    }
