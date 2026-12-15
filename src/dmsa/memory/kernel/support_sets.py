"""接入方向 03 的完整证据组合: 最终选取的优先序 (``SearchPolicy.evidence_sets`` 打开时使用).

03 负责建组、覆盖贪心与替换 (:func:`select_sets`); 本模块只做接线:

- **子问题规格**从查询确定性地派生: 英文单词、数字、按虚词切开的中文词段各是一个必需
  子问题; 再按一张领域词典补上查询问到的答案成分 —— 数额、期限、例外与限制
  (:mod:`support_spec_lexicon`)。只有查询词时, 一条同词却没有数额的句子与一条带数额的
  句子得分相同, 中文问英文记时更是一条都对不上。03 的贪心只认必需子问题的覆盖增益,
  没有规格时它一条都不选;
- **已登记支持组**: 证据状态开关打开时, 候选里带完整依据的结论连同依据所在的切片登记为
  一组 (依据不在候选里时补进来, 补进来的照样过有效性闸门)。这是「必须成套出现」的组:
  结论被交付时, 接线层保证它缺的依据紧跟其后 —— 03 的覆盖贪心不会给依据加分, 整组又
  比单条结论长, 单靠增益比较会落选;
- **取舍只在装不下时发生**: 候选条数超过 ``top_k``、或正文字符总数超过预算时, 才采用
  ``plan.order`` —— 03 选中的候选 (及其顺序) 排在前面, 其余候选保持原相关度顺序接在后面。
  条数与预算都装得下时不存在取舍, 保持相关度顺序 (03 在覆盖增益相同时先取更短的证据,
  把它的方案直接当作优先序会让首条变成更短但不对口的证据);
- 装包、预算与交付格式仍由现有装包器负责 —— 03 自己的渲染格式与证据包不同, 不替换。

与 03 文档的差异: 完整的子问题规格是答案成分 (如「金额 → 650」)。领域词典给出确定性
的一条路 (通用成分词, 不含具体地名、表名与金额); 模型提名规格是另一条路, 按共用的模型
实验协议另行联调, 词典不替代它。
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping, Sequence

from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.kernel.evidence_adapter import candidates_from_messages
from dmsa.memory.kernel.evidence_models import EvidenceBudget, FacetSpec
from dmsa.memory.kernel.evidence_sets import select_sets
from dmsa.memory.kernel.support_claims import claims_in, layout_of
from dmsa.memory.kernel.support_nodes import as_node
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_spec_lexicon import components
from dmsa.memory.kernel.support_state import SupportContext, resolve_support
from dmsa.observability import observe_count

Ranked = tuple[str, float, Mapping[str, object]]

_TOKEN = re.compile(r"[A-Za-z][A-Za-z'-]+|\d+(?:\.\d+)?|[\u4e00-\u9fff]+")
_CJK_SPLIT = re.compile(
    r"[的了吗呢吧啊呀是在有和与及或也对就被把从到对于关于请问多少什么哪怎样如何还是能否可以"
    r"需要应该是否已经]"
)
_ENGLISH_STOP = frozenset(
    (
        "a", "an", "the", "is", "are", "was", "were", "be", "been", "being", "am", "do",
        "does", "did", "what", "which", "who", "whom", "whose", "how", "where", "when",
        "why", "of", "in", "on", "at", "to", "for", "from", "with", "by", "and", "or",
        "not", "it", "its", "this", "that", "these", "those", "i", "me", "my", "we",
        "our", "you", "your",
    )
)
# 03 的候选池上限。
MAX_CANDIDATES = 64


def _variants(term: str) -> tuple[str, ...]:
    """英文词给出几种大小写写法 (03 按原文逐字匹配关键词)."""
    if not term[0].isascii():
        return (term,)
    return tuple(dict.fromkeys((term, term.capitalize(), term.upper())))


def query_specs(query: str, *, dictionary: bool = True) -> tuple[FacetSpec, ...]:
    """把查询切成子问题规格: 英文实词、数字与中文词段各是一个必需子问题.

    ``dictionary`` 打开时再按领域词典补上查询问到的答案成分 (数额 / 期限 / 例外);
    查询词与成分同名时只留成分那一条。关掉即回到只有查询词的规格。
    """
    terms: list[str] = []
    for token in _TOKEN.findall(query):
        if token[0].isascii() and not token[0].isdigit():
            lowered = token.casefold()
            if len(lowered) >= 2 and lowered not in _ENGLISH_STOP:
                terms.append(lowered)
        elif token[0].isdigit():
            terms.append(token)
        else:
            terms.extend(piece for piece in _CJK_SPLIT.split(token) if len(piece) >= 2)
    extra = components(query) if dictionary else ()
    named = {spec.facet for spec in extra}
    words = tuple(
        FacetSpec(term, keywords=_variants(term), label=term)
        for term in dict.fromkeys(terms)
        if term not in named
    )
    return (*words, *extra)


def _carrying_chunk(db: sqlite3.Connection, scope: str, node: str) -> str:
    """返回承载某个事实行或原文行的切片 ID; 找不到时返回空串."""
    parsed = as_node(node)
    row = db.execute(
        "SELECT id FROM chunks WHERE user_id=? AND message_id=? AND instr(text,?)>0 "
        "ORDER BY start LIMIT 1",
        (scope, parsed.key, parsed.body),
    ).fetchone()
    return str(row[0]) if row else ""


def _registered(
    db: sqlite3.Connection, scope: str, ids: Sequence[str], known_rev: int | None
) -> dict[str, tuple[str, ...]]:
    """候选里带完整依据的结论: (结论切片, 依据所在切片...) 登记为一组."""
    layout = layout_of(db, scope, ids)
    found, nodes = claims_in(db, scope, layout, ids)
    if not found:
        return {}
    verdicts = resolve_support(db, SupportContext(scope, known_rev=known_rev), nodes.values())
    groups: dict[str, tuple[str, ...]] = {}
    for (item, _text), node in nodes.items():
        for number, group in enumerate(verdicts[node].groups):
            premises = tuple(
                dict.fromkeys(
                    chunk
                    for chunk in (_carrying_chunk(db, scope, member) for member in group)
                    if chunk and chunk != item
                )
            )
            if premises:
                groups[f"{item}#{number}"] = (item, *premises)
    return groups


def select_order(
    store: CodingStore,
    scope: str,
    query: str,
    ranked: Sequence[Ranked],
    *,
    policy: SearchPolicy,
    valid_at: str | None,
    known_rev: int | None,
    top_k: int,
    as_of: AsOf | None,
) -> list[Ranked]:
    """按 03 的交付方案调整最终选取的顺序 (见模块说明); 不需要取舍时只保证成套交付."""
    specs = query_specs(query)
    if not specs or not ranked:
        return list(ranked)
    groups = (
        _registered(store.db, scope, [item[0] for item in ranked], known_rev)
        if policy.support_state
        else {}
    )
    known = {item[0] for item in ranked}
    fresh = sorted({member for group in groups.values() for member in group} - known)
    admitted = set(fresh) - policy_gate(
        store.db, scope, fresh, policy=policy, valid_at=valid_at, known_rev=known_rev
    ).dropped
    rows = {
        str(row["id"]): row
        for row in store.rows_by_ids(scope, tuple(cid for cid in fresh if cid in admitted), as_of)
    }
    by_id = {item[0]: item for item in ranked}
    by_id.update((cid, (cid, 0.0, dict(row))) for cid, row in rows.items())
    chars = sum(len(str(item[2]["text"])) for item in ranked) + sum(
        len(str(row["text"])) for row in rows.values()
    )
    if len(ranked) + len(rows) <= top_k and chars <= policy.max_chars:
        # 条数与预算都装得下: 不存在取舍, 保持相关度顺序。
        return _with_premises(list(ranked), groups, by_id)
    records: list[dict[str, object]] = [
        {"id": cid, "text": row["text"], "source": row["message_id"], "score": score}
        for cid, score, row in ranked
    ]
    records.extend(
        {"id": cid, "text": row["text"], "source": row["message_id"], "score": 0.0}
        for cid, row in rows.items()
    )
    plan = select_sets(
        candidates_from_messages(records, specs),
        specs=specs,
        budget=EvidenceBudget(policy.max_chars, policy.max_tokens, top_k),
        registered_groups=groups,
        annotate_missing=False,
        max_candidates=max(MAX_CANDIDATES, len(records)),
    )
    chosen = [by_id[cid] for cid in plan.order if cid in by_id]
    ordered = set(plan.order)
    observe_count("dmsa.sets.selected", len(chosen))
    final = [*chosen, *(item for item in ranked if item[0] not in ordered)]
    return _with_premises(final, groups, by_id)


def _shortest_per_head(groups: Mapping[str, Sequence[str]]) -> dict[str, tuple[str, ...]]:
    """每条结论保留成员最少的那一组: 结论有多组完整依据时任选一组."""
    picked: dict[str, tuple[str, ...]] = {}
    for members in groups.values():
        head = members[0]
        if head not in picked or len(members) < len(picked[head]):
            picked[head] = tuple(members)
    return picked


def _with_premises(
    final: list[Ranked], groups: Mapping[str, Sequence[str]], by_id: Mapping[str, Ranked]
) -> list[Ranked]:
    """结论被交付时紧跟它缺的依据.

    已登记支持组是必须成套出现的组; 03 的覆盖贪心只按子问题增益比较, 依据不加分子、
    整组又比单条结论长, 所以这一条由接线层保证。
    """
    attached: dict[str, list[Ranked]] = {}
    placed = {item[0] for item in final}
    for head, members in _shortest_per_head(groups).items():
        if head not in placed:
            continue
        missing = [
            by_id[member] for member in members[1:] if member not in placed and member in by_id
        ]
        if missing:
            attached[head] = missing
            placed.update(item[0] for item in missing)
    result: list[Ranked] = []
    for item in final:
        result.append(item)
        result.extend(attached.get(item[0], ()))
    return result


__all__ = ["query_specs", "select_order"]
