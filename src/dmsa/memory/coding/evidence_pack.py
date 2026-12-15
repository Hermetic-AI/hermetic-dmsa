"""证据装包: 邻居与关系扩展、限额冗余、预算裁剪与结构化定位信息."""

from __future__ import annotations

from collections.abc import Mapping

from dmsa.memory.coding.applicability import qualify
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.code_anchors import anchor_summary
from dmsa.memory.coding.episode_store import REL_SUPERSEDED_BY
from dmsa.memory.coding.episodes import SUPERSEDED_OUTCOME
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.packing import select_evidence
from dmsa.memory.coding.ranking import clean_symbols, is_stale_write
from dmsa.memory.coding.skeleton import extract_skeleton
from dmsa.memory.coding.snapshot import RepoSnapshot, stale_anchors
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.coding.truncate import fit_text
from dmsa.memory.coding.trust import STATE_DISPUTED, STATE_EVICTED
from dmsa.memory.coding.trust_store import states_map
from dmsa.memory.kernel.history_chain import history_chain
from dmsa.memory.kernel.root_cause import root_cause_note
from dmsa.memory.kernel.selector import BUG
from dmsa.memory.kernel.slots import evidence_slots
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_policy_gate import policy_gate, prepare_rows
from dmsa.memory.kernel.support_sets import select_order

# 来源头里最多列出的路径与符号个数, 避免头部过长挤占正文预算。
MAX_HEADER_PATHS = 3
MAX_HEADER_SYMBOLS = 6
# 邻居与关系扩展的分数折扣, 保证扩展证据排在原始命中之后。
EXPANSION_DISCOUNT = 0.5
RELATION_DISCOUNT = 0.6
# 扩展分数与父命中之间的最小间隔, 用于在父分为负时仍保持严格递减。
EXPANSION_EPSILON = 1e-9


def _discount(base: float, factor: float) -> float:
    """给扩展证据打分, 保证结果严格低于它的父命中.

    父命中是调分后的最终分, 可能是负值; 直接乘折扣会把负分放大成更接近零的数,
    从而把扩展证据顶到父命中之前, 所以取两个候选里更小的那个。
    """
    return min(base * factor, base - EXPANSION_EPSILON)


def _expand(
    store: CodingStore,
    user_id: str,
    ordered: list[str],
    ranks: dict[str, float],
    policy: SearchPolicy,
    as_of: AsOf | None = None,
) -> list[str]:
    """按邻居窗口与工程关系扩展候选切片.

    邻居与原切片同属一条消息, 因此写入序号与写入时刻一致, 无需再过滤;
    关系邻居可能来自更晚的写入, 需要按传入的时序坐标收敛.
    """
    expanded = list(ordered)
    seen = set(expanded)
    for cid in ordered:
        for neighbor in store.neighbors(user_id, cid, policy.neighbor_window):
            neighbor_id = str(neighbor["id"])
            if neighbor_id not in seen:
                seen.add(neighbor_id)
                ranks[neighbor_id] = _discount(ranks[cid], EXPANSION_DISCOUNT)
                expanded.append(neighbor_id)
    if policy.relation_window:
        for cid in list(expanded)[: policy.relation_window]:
            for related in store.relation_neighbors(user_id, cid, policy.relation_window, as_of):
                if related not in seen:
                    seen.add(related)
                    ranks[related] = _discount(ranks[cid], RELATION_DISCOUNT)
                    expanded.append(related)
    return expanded


def _header(item: Mapping[str, object]) -> str:
    """构造来源引用头, 带文件归属与符号, 让 Agent 能直接定位到要改的位置."""
    header = (
        f"[request={item['request_id']} session={item['session_id']} "
        f"message={item['message_id']} chars={item['start']}:{item['end']} "
        f"role={item['role']} outcome={item['outcome']}]"
    )
    paths = str(item.get("paths") or "").split()[:MAX_HEADER_PATHS]
    symbols = clean_symbols(str(item.get("symbols") or ""))[:MAX_HEADER_SYMBOLS]
    if paths:
        header += f"[path={' '.join(paths)}]"
    if symbols:
        header += f"[symbol={' '.join(symbols)}]"
    return header + "\n"


def build_hits(
    store: CodingStore,
    user_id: str,
    ordered: list[str],
    ranks: dict[str, float],
    top_k: int,
    policy: SearchPolicy,
    snapshot: RepoSnapshot | None = None,
    as_of: AsOf | None = None,
    *,
    query: str = "",
    notes: dict[str, str] | None = None,
    valid_at: str | None = None,
) -> list[SearchHit]:
    """扩展后按限额、冗余与预算装包，并附带结构化定位与骨架信息."""
    expanded = _expand(store, user_id, ordered, ranks, policy, as_of)
    rows = store.rows_by_ids(user_id, tuple(expanded), as_of)
    # 信任状态入装包: 已淘汰与已争议(连续被反驳超过正向证据)的条目不进证据交付,
    # 原文仍可按 ID 追溯; 单次反驳只降排序乘子, 状态不变, 不会被这里过滤。
    excluded = {
        chunk
        for chunk, state in states_map(store.db, user_id, tuple(expanded)).items()
        if state in (STATE_EVICTED, STATE_DISPUTED)
    }
    # 证据状态闸门 (开关打开时): 邻居与关系扩展、稠密通道和判别器带进来的候选
    # 没有经过候选阶段的核对, 装包前在这里过一遍; 部分断言过期的切片收窄为现行行。
    known = as_of.revision if as_of else None
    gate: GateResult | None = None
    if policy.support_state or policy.scope_revision:
        gate = policy_gate(
            store.db,
            user_id,
            tuple(str(row["id"]) for row in rows),
            policy=policy,
            query=query,
            valid_at=valid_at,
            known_rev=known,
        )
        excluded |= gate.dropped
        if gate.notes:
            notes = {**(notes or {}), **gate.notes}
    # 闸门与原文定位 (04) 的收窄落到行上: 来源头区间与正文同步改写。
    by_id = prepare_rows(
        store.db, user_id, rows, gate, policy=policy, query=query, known_rev=known
    )
    expanded.sort(key=lambda cid: (-ranks[cid], cid))
    ranked: list[tuple[str, float, Mapping[str, object]]] = []
    for cid in expanded:
        row = by_id.get(cid)
        if row is None or cid in excluded or row["outcome"] == "legacy_unverified":
            continue
        body = str(row["text"])
        # 历史整文件写入是旧快照, 直接注入会让当前仓库回退到过期版本。
        if policy.experience_weight and is_stale_write(body):
            continue
        # 默认保持旧行为: superseded 卡不进入结果。只有显式打开 lineage
        # 通道时, 才把它作为候选返回并标注, 供 Agent 判断"已被取代"。
        if policy.lineage_window == 0 and str(row["outcome"]) == SUPERSEDED_OUTCOME:
            continue
        ranked.append((cid, ranks[cid], dict(row)))
    # 整文件写入的旧快照只有首片带标记, 续接片看起来像普通代码;
    # 按来源消息整体判定, 避免把过期文件正文当成现行实现注入。
    stale_messages = {
        message_id
        for message_id, head in store.message_prefixes(
            user_id, tuple(str(item[2]["message_id"]) for item in ranked)
        ).items()
        if is_stale_write(head)
    }
    ranked = [entry for entry in ranked if str(entry[2]["message_id"]) not in stale_messages]
    if policy.evidence_sets:
        # 完整证据组合 (03) 只决定最终选取的优先序; 装包与预算仍在这里完成。
        ranked = select_order(
            store,
            user_id,
            query,
            ranked,
            policy=policy,
            valid_at=valid_at,
            known_rev=known,
            top_k=top_k,
            as_of=as_of,
        )
    if policy.applicability and query:
        ranked = qualify(query, ranked)
    substantive = [item for item in ranked if not item[2].get("diagnostic_only")]
    anchors = store.anchors_by_ids(user_id, tuple(item[0] for item in ranked))
    superseded = (
        store.lineage_targets(user_id, tuple(item[0] for item in ranked), REL_SUPERSEDED_BY)
        if policy.lineage_window > 0
        else {}
    )
    # 新旧卡文本近乎相同, 旧卡常被近重过滤掉; 因此同时在新卡上标注它取代了谁,
    # 让"这条经验已有更新版本"的信息确实能送到 Agent。
    supersedes = (
        store.lineage_sources(user_id, tuple(item[0] for item in ranked), REL_SUPERSEDED_BY)
        if policy.lineage_window > 0
        else {}
    )
    if as_of and superseded:
        targets = tuple({target for group in superseded.values() for target in group})
        visible_targets = {r["id"] for r in store.rows_by_ids(user_id, targets, as_of)}
        superseded = {
            cid: tuple(t for t in group if t in visible_targets)
            for cid, group in superseded.items()
        }
    hits: list[SearchHit] = []
    chain = ""
    if policy.history_chain:
        chain = history_chain(store, user_id, substantive, query, policy.history_chain, as_of)
        if policy.history_chain >= 2:
            chain += root_cause_note(substantive, chain)
    char_budget, token_budget = policy.max_chars, policy.max_tokens

    def deliver(cid: str, score: float, item: Mapping[str, object]) -> bool:
        nonlocal char_budget, token_budget
        if char_budget <= 0 or token_budget <= 0:
            return False
        diagnostic = bool(item.get("diagnostic_only"))
        source = _header(item)
        if not diagnostic:
            source = (chain if not hits else "") + source + (notes or {}).get(cid, "")
        if superseded.get(cid):
            source += "[superseded by " + " ".join(superseded[cid][:3]) + "]\n"
        if supersedes.get(cid):
            source += "[supersedes " + " ".join(supersedes[cid][:3]) + "]\n"
        chunk_anchors = () if diagnostic else anchors.get(cid, ())
        summary = anchor_summary(chunk_anchors)
        if summary:
            stale = stale_anchors(snapshot, chunk_anchors) if snapshot else ()
            marker = "[stale] " if stale else ""
            source += f"[anchors] {marker}{summary}\n"
        body = str(item["text"])
        if policy.skeleton_depth:
            skeleton = extract_skeleton(body, policy.skeleton_depth)
            if skeleton:
                source += f"[skeleton]\n{skeleton}\n"
        content = source + body
        size = estimate_tokens(content)
        if len(content) > char_budget or size > token_budget:
            important = [
                line
                for line in body.splitlines()
                if any(t in line.lower() for t in ("assert", "failed", "passed", "验证"))
            ]
            if query and important:
                focus = important[-1]
                pos = body.rfind(focus)
                if pos > 0:
                    body = body[pos:] + "\n[…]\n" + body[:pos]
            truncated = fit_text(source, body, char_budget, token_budget)
            if truncated is None and not hits and chain and not diagnostic:
                lines = chain.splitlines()
                compact = lines[1:5] if len(lines) >= 5 and lines[1].startswith("behavior=") else []
                if len(lines) > 1 and lines[1].startswith("behavior_conflict="):
                    compact = lines[1:2]
                if compact:
                    core = "\n".join(compact) + "\n"
                    cited = compact[0].partition(" @")[2].split()[0]
                    if (
                        cited in ranks
                        and len(core) <= char_budget
                        and estimate_tokens(core) <= token_budget
                    ):
                        if cid != cited:
                            return False
                        hits.append(SearchHit(cid, core, score))
                        char_budget -= len(core)
                        token_budget -= estimate_tokens(core)
                        return True
                source = source.removeprefix(chain)
                raw = source + body
                truncated = (
                    raw
                    if len(raw) <= char_budget and estimate_tokens(raw) <= token_budget
                    else fit_text(source, body, char_budget, token_budget)
                )
            if truncated is None:
                return False
            content, size = truncated, estimate_tokens(truncated)
        hits.append(SearchHit(cid, content, score))
        char_budget -= len(content)
        token_budget -= size
        return True

    slots = (
        evidence_slots(store, user_id, substantive, as_of)
        if policy.slot_packing and BUG.search(query)
        else None
    )
    select_evidence(ranked, top_k, policy, deliver, slots=slots)
    return hits
