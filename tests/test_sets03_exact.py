"""03 独立枚举。只借用 token 计量，不借用建组、求解、渲染或裁判。"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations
from random import Random

import pytest

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_exact import exhaustive_reference, optimize, ordered_ids
from dmsa.memory.kernel.evidence_groups import build_variants, prepare_context
from dmsa.memory.kernel.evidence_models import EvidenceBudget, FacetSpec
from dmsa.memory.kernel.evidence_models import EvidenceCandidate as Item
from dmsa.memory.kernel.evidence_render import validate_rendered
from dmsa.memory.kernel.evidence_sets import select_sets

Groups = dict[str, tuple[str, ...]]
Ids = tuple[str, ...]
CONFLICT = ("c", "d")
WEIGHTS = {"x": 3, "y": 2, "z": 1, "w": 1}
SPECS = tuple(FacetSpec(k, weight=w) for k, w in WEIGHTS.items())


def pool(seed: int) -> tuple[list[Item], Groups, EvidenceBudget]:
    """六个候选，允许备用组、共享前提、互斥、缺项和双预算。"""
    rng = Random(seed)
    items = [
        Item(
            cid,
            "证" * rng.randint(1, 15) + "X" * rng.randint(1, 22),
            score=rng.random(),
            facets=frozenset(k for k in WEIGHTS if rng.random() < 0.45),
        )
        for cid in "abcdef"
    ]
    groups = {"ab": ("a", "e", "f"), "bc": ("b", "f")}
    if seed % 2:
        groups["ad"] = ("a", "d")
    return items, groups, EvidenceBudget(rng.randint(32, 140), rng.randint(14, 80), 1 + seed % 4)


def measure(items: Sequence[Item], ids: Ids) -> tuple[int, int]:
    """小池无来源扩展字段，按约定独立拼出头与分隔符。"""
    text = "\n\n".join(f"[id={m.id}]\n{m.text}" for m in items if m.id in ids)
    return len(text), estimate_tokens(text)


def valid(items: Sequence[Item], groups: Groups, budget: EvidenceBudget, ids: Ids) -> bool:
    chars, tokens = measure(items, ids)
    return (
        len(ids) <= budget.max_items
        and chars <= budget.char_budget
        and tokens <= budget.token_budget
        and not set(CONFLICT) <= set(ids)
        and all(
            any(set(g) <= set(ids) for g in groups.values() if g[0] == head)
            for head in set(ids) & {g[0] for g in groups.values()}
        )
    )


def value(items: Sequence[Item], groups: Groups, ids: Ids) -> int:
    """只计算有完整证明的成员，每个要素最多计一次。"""
    eligible = set(ids)
    for head in {g[0] for g in groups.values()}:
        if not any(set(g) <= set(ids) for g in groups.values() if g[0] == head):
            eligible.discard(head)
    if set(CONFLICT) <= set(ids):
        return 0
    return sum(
        WEIGHTS[f] for f in {k for item in items if item.id in eligible for k in item.facets}
    )


def oracle(items: list[Item], groups: Groups, budget: EvidenceBudget) -> Ids:
    """直接枚举原始子集，和产品中的组枚举使用不同搜索空间。"""
    return min(
        (
            ids
            for n in range(budget.max_items + 1)
            for ids in combinations([item.id for item in items], n)
            if valid(items, groups, budget, ids)
        ),
        key=lambda ids: (
            -value(items, groups, ids),
            measure(items, ids),
            sorted((-m.score, m.id) for m in items if m.id in ids),
        ),
    )


def experiment(seed: int) -> dict[str, Ids]:
    items, groups, budget = pool(seed)
    exact = oracle(items, groups, budget)
    plan = select_sets(
        items,
        specs=SPECS,
        budget=budget,
        registered_groups=groups,
        conflict_inputs=[CONFLICT],
        annotate_missing=False,
        allow_partial=False,
    )
    ref = exhaustive_reference(
        items, specs=SPECS, budget=budget, registered_groups=groups, conflict_inputs=[CONFLICT]
    )
    assert valid(items, groups, budget, plan.order)
    assert (plan.total_chars, plan.total_tokens) == measure(items, plan.order)
    assert set(plan.order) == set(ref.selected) == set(exact)
    assert sum(WEIGHTS[f] for f in plan.covered_facets) == value(items, groups, exact)
    ctx = prepare_context(items, specs=SPECS, registered_groups=groups, conflict_inputs=[CONFLICT])
    whole = ordered_ids(optimize(ctx, build_variants(ctx, budget), budget, exact_limit=0), ctx)
    assert valid(items, groups, budget, whole)
    arms = {"sets": plan.order, "oracle": exact, "whole": whole}
    for arm in ("rank", "greedy"):
        picked: Ids = ()
        seen: set[str] = set()
        while len(picked) < budget.max_items:
            candidates = []
            for row in items:
                if row.id in picked or set(CONFLICT) <= {*picked, row.id}:
                    continue
                chars, tokens = measure(items, (*picked, row.id))
                if chars <= budget.char_budget and tokens <= budget.token_budget:
                    gain = sum(WEIGHTS[k] for k in row.facets - seen)
                    if arm == "rank" or gain:
                        candidates.append((gain if arm == "greedy" else 0, row.score, row.id))
            if not candidates:
                break
            picked = (*picked, max(candidates)[2])
            seen.update(k for row in items if row.id in picked for k in row.facets)
        arms[arm] = picked
    return arms


@pytest.mark.parametrize("seed", range(128))
def test_independent_enumeration(seed: int) -> None:
    experiment(seed)


def test_shared_premise_charged_once() -> None:
    rows = [
        Item("a", "a", facets=frozenset("x")),
        Item("b", "b", facets=frozenset("y")),
        Item("p", "p"),
    ]
    plan = select_sets(
        rows,
        registered_groups={"1": ("a", "p"), "2": ("b", "p")},
        budget=EvidenceBudget(max_items=3),
    )
    assert plan.complete
    assert set(plan.order) == {"a", "b", "p"}
    assert plan.rendered.count("[id=p]") == 1
    assert validate_rendered(plan.rendered, plan).ok


def test_overlap_has_one_physical_interval() -> None:
    rows = [
        Item("a", "abcdef", source="M", span=(0, 6), facets=frozenset("x")),
        Item("p", "defghi", source="M", span=(3, 9)),
    ]
    plan = select_sets(
        rows, registered_groups={"1": ("a", "p")}, budget=EvidenceBudget(max_items=1)
    )
    assert plan.rendered == "[id=a source=M span=0:9]\nabcdefghi"
    assert plan.complete
    assert validate_rendered(plan.rendered, plan).ok


def test_missing_or_incompatible_premise_never_becomes_singleton() -> None:
    rows = [
        Item("a", "approve", revision="v2", facets=frozenset("x")),
        Item("b", "old", revision="v1"),
    ]
    for p in ("b", "missing"):
        assert not select_sets(rows, registered_groups={"1": ("a", p)}).order


def test_notes_and_text_must_be_visible_under_their_own_header() -> None:
    rows = [
        Item("a", "answer only", guards=("only",), facets=frozenset("x")),
        Item("aa", "only", facets=frozenset("y")),
    ]
    plan = select_sets(rows)
    report = validate_rendered(plan.rendered.replace("[id=a]\n", ""), plan)
    assert not report.ok
    assert not next(m for m in report.members if m.candidate_id == "a").visible
    cut = validate_rendered(plan.rendered.replace("answer only", "answer"), plan)
    assert not cut.ok
    assert cut.broken_member_ids() == ("a",)


def test_cycle_does_not_make_a_proof() -> None:
    items = [Item("a", "head", facets=frozenset("x")), Item("b", "premise")]
    groups = {"ab": ("a", "b"), "ba": ("b", "a")}
    assert not select_sets(items, registered_groups=groups).order


def test_transitive_and_or() -> None:
    items = [
        Item("a", "head", facets=frozenset("x")),
        Item("b", "premise"),
        Item("c", "short"),
        Item("d", "long" * 20),
    ]
    groups = {"ab": ("a", "b"), "bc": ("b", "c"), "ad": ("a", "d")}
    assert set(select_sets(items, registered_groups=groups).order) == {"a", "b", "c"}
    small = EvidenceBudget(max_items=2)
    assert set(select_sets(items, registered_groups=groups, budget=small).order) == {"a", "d"}
    assert not select_sets(items, registered_groups=groups, budget=EvidenceBudget(32, 32, 2)).order


def matrix(size: int = 1024) -> dict[str, object]:
    """独立小池记录，保留每轮选中编号和组内缺项，供 06 核查。"""
    from collections import Counter

    totals: dict[str, Counter[str]] = {}
    ledger = []
    for seed in range(size):
        items, groups, budget = pool(seed)
        arms = experiment(seed)
        best = value(items, groups, arms["oracle"])
        entry = {}
        for name, ids in arms.items():
            score = value(items, groups, ids)
            chars, tokens = measure(items, ids)
            assert chars <= budget.char_budget
            assert tokens <= budget.token_budget
            assert len(ids) <= budget.max_items
            ok = valid(items, groups, budget, ids)
            a = totals.setdefault(name, Counter())
            a.update(
                {
                    "score": score,
                    "optimal": int(score == best),
                    "broken": int(not ok),
                    "chars": chars,
                    "tokens": tokens,
                    "full": int(score == 7),
                    "safe_full": int(ok and score == 7),
                    "nonempty": int(bool(ids)),
                    "gap": best - score,
                }
            )
            entry[name] = ["".join(ids), score, ok]
        ledger.append(entry)
    return {"columns": ["selected", "value", "intact"], "totals": totals, "by_seed": ledger}
