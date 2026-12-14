"""七个 SearchPolicy 开关的合成语料构造：每开关一个最小语料与机制探针。

每个构造器写入一个独立 scope 的最小语料，语义只覆盖对应开关的机制面：
关系扩展 / 验证加成 / 观测配对 / 槽位装包 / 历史链回执 / 适用性过滤 / 取代链。
语料是自建的合成对照，只证明机制可判别，不估计真实分布（`official_score` 恒为 null）。
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from benchmarks.coding import lineage_replay
from dmsa.errors import DMSAError
from dmsa.gradient.replay_models import ReplayCase
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.slots import evidence_slots

CASES_PER_SWITCH = 2
TAGS = ("a", "b")


@dataclass(frozen=True)
class Fixture:
    """一个开关语料的回放样本、机制探针事实与可选透明度评分器。"""

    cases: tuple[ReplayCase, ...]
    mechanism: dict[str, Any]
    scorer: Any = None


def _chunk(memory: CodingMemory, scope: str, prefix: str) -> str:
    """按正文前缀定位切片稳定 ID。"""
    for row in memory.store.rows(scope):
        if str(row["text"]).startswith(prefix):
            return str(row["id"])
    raise DMSAError(f"chunk not found: {scope} {prefix!r}")


def _scores(memory: CodingMemory, scope: str, query: str, policy: SearchPolicy) -> dict[str, float]:
    return {hit.id: hit.score for hit in memory.search(query, scope, 8, policy)}


def _case(
    case_id: str, scope: str, query: str, relevant: tuple[str, ...], top_k: int
) -> ReplayCase:
    return ReplayCase(case_id, scope, query, relevant, f"switch-{case_id}", top_k=top_k)


def relation(memory: CodingMemory, tag: str) -> Fixture:
    """共享 touches_file 关系目标的邻接切片，只在 relation_window 扩展时进入证据。"""
    scope = f"sw-relation-{tag}"
    memory.add(
        f"r-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", f"调度器 scheduler_run 任务队列 需要修复 {tag}"),
            SourceMessage(
                "assistant",
                f"scheduler_run 调度入口说明 {tag}\n"
                f"```python path=src/sched_{tag}.py\n"
                f"def scheduler_run_{tag}():\n    return dispatch_task()\n```\n",
            ),
            SourceMessage(
                "assistant",
                f"dispatch_task 重试修复 gold 重试次数上限为 3 {tag}\n"
                f"```python path=src/sched_{tag}.py\n"
                f"def wrapper_{tag}():\n    return dispatch_task()\n```\n",
            ),
        ],
    )
    gold = _chunk(memory, scope, "dispatch_task 重试修复")
    shared = memory.store.db.execute(
        "SELECT COUNT(DISTINCT chunk_id) FROM code_relations WHERE user_id=? AND target=?",
        (scope, f"src/sched_{tag}.py"),
    ).fetchone()[0]
    case = _case(f"relation-{tag}", scope, "scheduler_run 调度 任务队列", (gold,), 3)
    return Fixture((case,), {"shared_relation_target_chunks": int(shared)})


def verification(memory: CodingMemory, tag: str) -> Fixture:
    """补丁源切片经验证事件进入 checked 集合，验证加成只轻微调分。"""
    scope = f"sw-verification-{tag}"
    memory.add(
        f"r-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", f"widget 修复 需要 patch {tag}"),
            SourceMessage(
                "assistant",
                f"widget 修复补丁 {tag}\n"
                f"```python path=src/widget_{tag}.py\n"
                f"def fix_widget_{tag}():\n    return patched()\n```\n"
                f"验证: pytest tests/test_widget_{tag}.py::test_fix -q: 1 passed",
            ),
            SourceMessage("assistant", f"widget patch 处理的另一段说明 {tag}"),
        ],
    )
    patch_chunk = _chunk(memory, scope, f"widget 修复补丁 {tag}")
    query = "widget 修复 patch"
    before = _scores(memory, scope, query, SearchPolicy())
    after = _scores(memory, scope, query, SearchPolicy(verification_weight=1.0))
    delta = round(after.get(patch_chunk, 0.0) - before.get(patch_chunk, 0.0), 6)
    case = _case(f"verification-{tag}", scope, query, (patch_chunk,), 2)
    return Fixture((case,), {"patch_chunk_score_delta": delta})


def observation(memory: CodingMemory, tag: str) -> Fixture:
    """同指标相反条件观测对：condition_notes 配对加成并附诊断笔记。"""
    scope = f"sw-observation-{tag}"
    memory.add(
        f"r-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", f"bug 跨租户价格 读错 {tag}"),
            SourceMessage("tool", "单租户价格正确"),
            SourceMessage("tool", "跨租户价格错误"),
        ],
    )
    positive = _chunk(memory, scope, "单租户价格正确")
    negative = _chunk(memory, scope, "跨租户价格错误")
    query = "bug 跨租户价格 读错"
    hits = memory.search(query, scope, 4, SearchPolicy(observation_weight=1.0))
    case = _case(f"observation-{tag}", scope, query, (positive, negative), 2)
    return Fixture(
        (case,),
        {"observation_notes_attached": any("[observed " in hit.content for hit in hits)},
    )


def _slots(memory: CodingMemory, scope: str, query: str) -> dict[str, list[str]]:
    rows = {str(row["id"]): dict(row) for row in memory.store.rows(scope)}
    found = memory.search(query, scope, 8, SearchPolicy())
    ranked = [(hit.id, hit.score, rows[hit.id]) for hit in found]
    slots = evidence_slots(memory.store, scope, ranked, None)
    return {cid: sorted(names) for cid, names in slots.items()}


def slot_packing(memory: CodingMemory, tag: str) -> Fixture:
    """槽位覆盖效用改变装包次序: trigger 槽位原文只在槽位装包时补进前三。"""
    scope = f"sw-slot_packing-{tag}"
    memory.add(
        f"r-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", f"widget bug 修复 失败 {tag}"),
            SourceMessage(
                "assistant",
                f"widget 修复补丁 {tag}\n"
                f"```python path=src/slot_{tag}.py\n"
                f"def fix_slot_{tag}():\n    return patched()\n```\n"
                f"验证: pytest tests/test_slot_{tag}.py::test_fix -q: 1 passed",
            ),
            SourceMessage("tool", f"pytest tests/test_slot_{tag}.py::test_fix -q: 1 passed"),
            SourceMessage("assistant", f"widget 失败症状说明 bug 症状表现 {tag}"),
            SourceMessage("assistant", f"widget 回归分析 bug 修复影响面 {tag}"),
        ],
    )
    trigger = _chunk(memory, scope, f"widget bug 修复 失败 {tag}")
    patch = _chunk(memory, scope, f"widget 修复补丁 {tag}")
    query = "widget bug 修复"
    order = {
        name: [hit.id for hit in memory.search(query, scope, 3, policy)]
        for name, policy in (("default", SearchPolicy()), ("enabled", SearchPolicy(slot_packing=1)))
    }
    case = _case(f"slot_packing-{tag}", scope, query, (trigger, patch), 3)
    return Fixture(
        (case,),
        {
            "hit_order_changed": order["default"] != order["enabled"],
            "slots": _slots(memory, scope, query),
        },
    )


def history_chain(memory: CodingMemory, tag: str) -> Fixture:
    """历史链回执附着在首个实证命中上，只改变交付内容与 token 成本。"""
    scope = f"sw-history_chain-{tag}"
    memory.add(
        f"r-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", f"widget test_fix 失败 修复 {tag}"),
            SourceMessage("tool", f"tests/test_widget_{tag}.py::test_fix FAILED assertion"),
            SourceMessage(
                "assistant",
                f"修复方案: 调整 widget 处理 {tag}\n"
                f"```python path=src/hist_{tag}.py\n"
                f"def fix_hist_{tag}():\n    return 1\n```",
            ),
        ],
    )
    fix = _chunk(memory, scope, f"修复方案: 调整 widget 处理 {tag}")
    query = "widget test_fix 修复"
    hits = memory.search(query, scope, 3, SearchPolicy(history_chain=2))
    case = _case(f"history_chain-{tag}", scope, query, (fix,), 3)
    return Fixture(
        (case,),
        {"history_chain_note_attached": any("[history-chain]" in hit.content for hit in hits)},
    )


def applicability(memory: CodingMemory, tag: str) -> Fixture:
    """跨租户 sku 观测组对过期查询拒答，适用修法只在 applicability 打开时进入证据。"""
    scope = f"sw-applicability-{tag}"
    memory.add(
        f"r1-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", f"缓存 cache 过期 ttl 失效 修复 fix {tag}"),
            SourceMessage(
                "tool",
                f"缓存 cache 过期 ttl 复现 fix: 跨租户两个租户写入同一 sku 商品编号, "
                f"读回价格不一致 {tag}",
            ),
            SourceMessage(
                "assistant",
                f"缓存 cache 过期退避修复 fix {tag}\n"
                f"```python path=src/cache_{tag}.py\n"
                f"def fix_cache_{tag}():\n    return drop()\n```\n",
            ),
        ],
    )
    memory.add(
        f"r2-{tag}",
        scope,
        f"sess2-{tag}",
        [
            SourceMessage("user", f"修复请求 {tag}"),
            SourceMessage("assistant", f"缓存 cache 过期 ttl 失效的正确修法 fix: 重建条目 {tag}"),
        ],
    )
    gold = _chunk(memory, scope, "缓存 cache 过期 ttl 失效的正确修法")
    query = "缓存 cache 过期 ttl 失效 fix"
    hits = memory.search(query, scope, 2, SearchPolicy(applicability=1))
    case = _case(f"applicability-{tag}", scope, query, (gold,), 2)
    return Fixture(
        (case,),
        {"refusal_diagnostic_delivered": any("Insufficient evidence" in h.content for h in hits)},
    )


def lineage(memory: CodingMemory, tag: str) -> Fixture:
    """三事件取代语义复用 lineage_replay 语料构造与透明度真相表。"""
    task = SimpleNamespace(id=f"sw-{tag}", query=f"sw-{tag} handle 版本比较 修复")
    cases, truth = lineage_replay._build_cases(memory, (task,))
    scorer = lineage_replay._transparency(truth)
    return Fixture(cases, {"supersession_semantics": "three-event"}, scorer)


BUILDERS = {
    "relation_window": relation,
    "verification_weight": verification,
    "observation_weight": observation,
    "slot_packing": slot_packing,
    "history_chain": history_chain,
    "applicability": applicability,
    "lineage_window": lineage,
}
