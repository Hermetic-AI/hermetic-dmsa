"""在查询可见的历史中寻找同一检查在两种修法下的相反观察。

判别器被触发却一条笔记都不产出是已知的语料侧现象（冻结语料里没有「同一 check 在两个
补丁下判定相反」的样本），因此把「触发 / 零产出 / 产出条数」记进常驻计数器，让回归门禁
能持续看见它，而不是每轮重新人工诊断。计数器见 :mod:`dmsa.observability.metrics`。

判定来源与 :func:`dmsa.memory.adapters.verification.verdicts` 共用
:func:`dmsa.memory.coding.extraction.line_verdict`: ``0 failed`` / ``0 errors`` 剔除后不算
失败、``0 passed`` 不算通过、混合信号按失败计; 覆盖退出码行(``exit code N``, 非零即失败)
与断言展开行(``actual=…`` 即失败)。锚定仍是「一行恰有一个 check」, 参数化用例的引号/
括号收尾也认。
"""

from __future__ import annotations

import re

from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.coding.trust_store import evicted_ids
from dmsa.observability.metrics import get_registry

TRIGGERED = "dmsa_selector_diagnostic_triggered_total"
ZERO_OUTPUT = "dmsa_selector_diagnostic_zero_output_total"
NOTES = "dmsa_selector_diagnostic_notes_total"

BUG = re.compile(
    r"\b(bug|wrong|crash|stale|error|fails?|failed|failure|regression|incorrect|fix)\b|失败|异常|修复|错误|故障|读错|不符",
    re.I,
)
CHECK = re.compile(
    r"(?<![\w./\\-])[\w./\\-]+\.py(?:::[\w.-]+)+(?:\[[^\]\r\n]*\])?(?=[\s'\")\]]|$)"
)


def _record(notes: int) -> None:
    """把一次已触发的判别记进常驻计数器；三个计数器都随首次触发显式创建。"""
    registry = get_registry()
    triggered = registry.counter(TRIGGERED, help="判别器进入判别的次数")
    produced = registry.counter(NOTES, help="判别器产出的诊断笔记条数")
    empty = registry.counter(ZERO_OUTPUT, help="触发判别但零产出的次数")
    triggered.inc()
    produced.inc(max(notes, 0))
    if not notes:
        empty.inc()


def discriminate(
    store: CodingStore,
    scope: str,
    query: str,
    ranks: dict[str, float],
    policy: SearchPolicy,
    as_of: AsOf | None,
) -> dict[str, str]:
    """限定十二个种子、两跳、四十八个新增节点，比较至多二十四条原文。"""
    if not ranks or not policy.diagnostic_weight or not BUG.search(query):
        return {}
    notes = _discriminate(store, scope, query, ranks, policy, as_of)
    _record(len(notes))
    return notes


def _discriminate(
    store: CodingStore,
    scope: str,
    query: str,
    ranks: dict[str, float],
    policy: SearchPolicy,
    as_of: AsOf | None,
) -> dict[str, str]:
    """判别主体；调用方已确认触发条件并负责记账。"""
    if not ranks or not policy.diagnostic_weight or not BUG.search(query):
        return {}
    seeds = sorted(ranks, key=lambda k: (-ranks[k], k))[:12]
    slots = ",".join("?" for _ in seeds)
    # 只跨越调用/栈帧→定义这样的互补关系，不按同名文件泛化。
    clause, params = as_of_filter("c", as_of)
    graph = store.db.execute(
        "SELECT DISTINCT b.chunk_id FROM code_relations a JOIN code_relations b "
        "ON b.user_id=a.user_id AND b.target=a.target JOIN chunks c ON c.id=b.chunk_id "
        f"WHERE a.user_id=? AND a.chunk_id IN ({slots}) AND a.rel_type IN "
        "('calls_at','frame_at','defines_at') "
        "AND b.rel_type IN ('calls_at','frame_at','defines_at') "
        "AND (a.rel_type='defines_at')<>(b.rel_type='defines_at') "
        + clause
        + " ORDER BY b.chunk_id LIMIT 12",
        (scope, *seeds, *params),
    ).fetchall()
    top = max(ranks.values())
    blocked = evicted_ids(store.db, scope, tuple(r[0] for r in graph))
    for row in graph:
        if row[0] not in blocked:
            ranks.setdefault(row[0], top * 0.75)
    cards = store.db.execute(
        f"SELECT DISTINCT card FROM evidence_fields WHERE user_id=? "
        f"AND (chunk IN ({slots}) OR card IN ({slots})) ORDER BY card LIMIT 12",
        (scope, *seeds, *seeds),
    ).fetchall()
    ids = tuple(r[0] for r in cards)
    if not ids:
        return {}
    visible = {
        str(r["id"]): r
        for r in store.rows_by_ids(scope, ids, as_of)
        if r["outcome"] == "reported_success"
    }
    if len(visible) < 2:
        return {}
    slots = ",".join("?" for _ in visible)
    entries = list(
        store.db.execute(
            "SELECT card,field,chunk,start,end FROM evidence_fields WHERE user_id=? "
            f"AND card IN ({slots}) AND field IN ('patch','validation','before_test') "
            "ORDER BY card,field,chunk,start LIMIT 48",
            (scope, *visible),
        )
    )
    source_ids = tuple(dict.fromkeys(r["chunk"] for r in entries))[:24]
    rows = {r["id"]: r for r in store.rows_by_ids(scope, source_ids, as_of)}
    evicted = evicted_ids(store.db, scope, (*visible, *rows))
    patches: dict[str, tuple[str, str]] = {}
    observations: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    patch_ids: dict[str, str] = {}
    for entry in entries:
        cid, card = entry["chunk"], entry["card"]
        if cid not in rows or cid in evicted or card in evicted:
            continue
        row = rows[cid]
        body = row["text"][entry["start"] - row["start"] : entry["end"] - row["start"]]
        if entry["field"] == "patch":
            patch_ids[card] = cid
            patches[card] = (str(visible[card]["paths"]).split()[0], body.strip())
            continue
        for line in body.splitlines():
            checks = CHECK.findall(line)
            state = line_verdict(line)
            if len(checks) == 1 and state:
                observations.setdefault((checks[0], entry["field"]), []).append(
                    (card, state, cid)
                )
    best = max(ranks.values())
    notes: dict[str, str] = {}
    for (test, phase), group in observations.items():
        verdicts: dict[tuple[str, str], set[str]] = {}
        for card, state, _ in group:
            if card in patches:
                verdicts.setdefault(patches[card], set()).add(state)
        for card, state, cid in group:
            if card not in patches or len(verdicts[patches[card]]) != 1:
                continue
            for other, opposite, rival in group:
                if (
                    other in patches
                    and patches[other] != patches[card]
                    and opposite != state
                    and len(verdicts[patches[other]]) == 1
                ):
                    ranks[cid] = max(ranks.get(cid, 0.0), best + 0.01 * policy.diagnostic_weight)
                    notes[cid] = (
                        f"[same check={test} phase={phase} {state} patch={patch_ids[card]}; "
                        f"{opposite} evidence={rival} patch={patch_ids[other]}]\n"
                    )
                    break
    return notes
