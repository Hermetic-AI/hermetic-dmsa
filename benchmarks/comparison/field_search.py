"""逐题领域字段索引及条件重排。索引只产生检索词，不直接交付原件。"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

from benchmarks.comparison.domain_extract import extract_events
from benchmarks.comparison.domain_program import domain_view
from benchmarks.comparison.field_revision import resolve
from benchmarks.comparison.revision_graph import verified_view
from benchmarks.comparison.semantic_revision import semantic_view
from dmsa.console.comparison.store import Json
from dmsa.memory import SearchHit


def text_of(hit: SearchHit) -> str:
    """去掉检索器生成的请求头。"""
    return hit.content.split("]\n", 1)[-1] if hit.content.startswith("[request=") else hit.content


def owner(s: str) -> str:
    """仅在单一明确归属时比较，混合主体不推断。"""
    labels = set(re.findall(r"同事|客户|本人|我(?!们)|朋友|家人", s.replace("本人", "我")))
    return next(iter(labels)) if len(labels) == 1 else ""


def conflicts(query: str, text: str, day: str | None) -> list[str]:
    """识别明确的归属、范围与失效边界；历史查询保留旧证据。"""
    reasons = []
    if owner(query) and owner(text) and owner(query) != owner(text):
        reasons.append("owner")
    for group in (("去程", "回程"), ("生产环境", "测试环境", "开发环境")):
        a, b = ({k for k in group if k in s} for s in (query, text))
        if a and b and a.isdisjoint(b):
            reasons.append("scope")
    if not re.search(r"曾经|原来|之前|历史|当时|作废|过期|旧|过去|原先|\d{4}-\d\d-\d\d", query):
        if re.search(r"(?:已失效|已作废|不再有效)[。.!！]?$", text.strip()) and not re.search(
            r"改为|更正|更新|现在|最新|未作废|并非|没有", text
        ):
            reasons.append("invalid")
        expiry = re.search(r"(?:有效期至|有效至|截止到)\s*(\d{4}-\d\d-\d\d)", text)
        if expiry and day:
            try:
                if date.fromisoformat(expiry[1]) < date.fromisoformat(day[:10]):
                    reasons.append("expired")
            except ValueError:
                pass
    return reasons


def strength(query: str, field: Json) -> int:
    """要求字段名、主体、值的完整短语匹配，单个弱信号不能抢占首位。"""
    if field.get("state") != "bound" or not field.get("quote"):
        return 0
    terms = {str(field.get(k) or "").strip().casefold() for k in ("name", "subject", "value")}
    return sum(len(t) >= 2 and t in query.casefold() for t in terms)


def select_hits(
    query: str,
    hits: list[SearchHit],
    positions: dict[str, int],
    log: Json,
    day: str | None,
    k: int,
    lookup: Callable[[str], list[SearchHit]] | None,
    *,
    revision: bool = False,
    semantic: bool = False,
    refinement: str | None = None,
) -> list[SearchHit]:
    """P0 稳定分层，P1 通过原检索器核验候选，保留来源、时间和权限约束。"""
    fields = {m["origin"]: m.get("fields", []) for m in log.get("messages", [])}
    pool = {h.id: h for h in hits}
    base = list(pool)
    probes = []
    if lookup:
        anchors = {
            (f["name"], f["kind"])
            for h in hits
            for f in fields.get(positions.get(h.id), [])
            if f.get("state") == "bound"
            and f.get("quote")
            and f["quote"] in text_of(h)
            and not conflicts(query, text_of(h), day)
        }
        present = {positions.get(h.id) for h in hits}
        for pos, rows in fields.items():
            if pos in present:
                continue
            for field in rows:
                weight = strength(query, field)
                if field.get("state") != "bound" or not field.get("quote"):
                    continue
                if (field["name"], field["kind"]) in anchors:
                    weight += 1
                if weight and not conflicts(query, field["quote"], day):
                    probes.append((-weight, pos, field["quote"]))
        # 同一查询命中的字段按支持度选取，最多用四个原句回查真实索引。
        probes = sorted(set(probes))[:4]
        for _, pos, phrase in probes:
            for h in lookup(phrase):
                if positions.get(h.id) == pos and phrase in text_of(h):
                    pool.setdefault(h.id, h)
    decisions: list[Json] = []
    for cid, hit in pool.items():
        text = text_of(hit)
        origin = positions.get(cid)
        reasons = conflicts(query, text, day)
        weight = max(
            (
                strength(query, f)
                for f in fields.get(origin, [])
                if f.get("quote") and f["quote"] in text
            ),
            default=0,
        )
        tier = -1 if reasons else int(weight >= 2)
        decisions.append({"id": cid, "tier": tier, "matches": weight, "conflicts": reasons})
    order = sorted(decisions, key=lambda d: -int(d["tier"]))
    chosen = [row["id"] for row in order if row["id"] in base or not row["conflicts"]][:k]
    if semantic or refinement:
        delivered = {positions[cid]: text_of(pool[cid]) for cid in chosen if cid in positions}
        if len(delivered) == len(chosen):
            excluded = semantic_view(query, delivered, day, log)
            if refinement in ("domain","layers"):
                bundle=extract_events(query,delivered)
                log["domain_events"]=bundle
                excluded=domain_view(query,delivered,day,log["semantic_revision"],bundle,log,refinement=="layers")
                log["final_hidden"]=sorted(excluded)
            elif refinement:
                excluded = verified_view(
                    query, delivered, day, log["semantic_revision"], log, refinement == "verified"
                )
                log["final_hidden"] = sorted(excluded)
            chosen = [cid for cid in chosen if positions[cid] not in excluded]
        else:
            log["semantic_revision"] = {"status": "ambiguous_source", "hidden": []}
    elif revision:
        delivered = {positions[cid]: text_of(pool[cid]) for cid in chosen if cid in positions}
        links = resolve(query, fields, delivered, day)
        hidden = {link["hidden"] for link in links}
        chosen = [cid for cid in chosen if positions.get(cid) not in hidden]
        log["revisions"] = links
    log.update(
        decisions=decisions,
        probes=len(probes),
        new_candidates=len(pool) - len(base),
        added=sum(cid not in base for cid in chosen),
        changed=chosen != base,
    )
    return [pool[cid] for cid in chosen]
