"""旁路记录真实装包输入和回执；不改参数、排序、返回值或产品文件。"""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from fastapi.testclient import TestClient
from probes import Probe, Record, audit, check, digest

from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from dmsa.memory.coding import evidence_pack, retrieval
from dmsa.memory.coding.models import SearchHit
from dmsa.memory.kernel.evidence_render import source_header
from dmsa.memory.kernel.evidence_text import answer_facets
from dmsa.memory.kernel.features import FEATURES
from dmsa.memory.kernel.support_sets import Delivery, Ranked, relevant_rows
from dmsa.memory.kernel.support_spec_lexicon import query_specs


def sources(memory: CodingMemory, case: Probe) -> dict[str, tuple[int, str]]:
    """短消息必须各有一条、同域、未截断的原件。"""
    rows = memory.store.db.execute(
        "SELECT id, request_id, message_id, text FROM chunks WHERE user_id='test'"
    )
    refs = {}
    for cid, key, mid, body in rows:
        check(case.texts[int(key)] == body, "入库原文有变化")
        refs[cid] = (int(key), mid)
    check(
        len(refs) == len(case.texts)
        and {key for key, _ in refs.values()} == set(range(len(case.texts))),
        "原件集合异常",
    )
    return refs


@contextmanager
def observe(case: Probe, enabled: bool, refs: dict[str, tuple[int, str]]) -> Iterator[Record]:
    """拦截点在两种挑选器之前。核对行与分数，另记 03 的依赖和相关性判定。"""
    stats: Record = {}
    name = "pack_sets" if enabled else "select_evidence"
    target = getattr(evidence_pack, name)
    with patch.object(evidence_pack, name, wraps=target) as spy:
        yield stats
    check(spy.call_count == 1, "装包调用次数异常")
    args = spy.call_args.args
    ranked: list[Ranked] = args[0]
    pool = [(cid, score, source_header(row), str(row["text"])) for cid, score, row in ranked]
    stats["pool_digest"] = digest(pool)
    stats["source_ids"] = refs
    stats["pool_headers"] = [header for _, _, header, _ in pool]
    check(all(body == case.texts[refs[cid][0]] for cid, _, _, body in pool), "池内正文变化")
    stats["pool"] = [(refs[cid][0], score) for cid, score, _, _ in pool]
    if enabled:
        stats["eligible"] = [refs[cid][0] for cid, _, _ in relevant_rows(ranked, case.query)]
        specs = query_specs(case.query)
        stats["facets"] = {
            refs[cid][0]: sorted(answer_facets(body, specs, case.query)) for cid, _, _, body in pool
        }
        stats["proofs"] = {
            refs[head][0]: [
                [refs.get(cid, (-1, ""))[0] for cid, _ in group]
                for options in claims.values()
                for group in options
            ]
            for head, claims in args[2].items()
        }
        stats["extra"] = [refs[cid][0] for cid, _, _ in ranked if cid not in args[1]]


def _search(client: TestClient, case: Probe) -> list[SearchHit]:
    response = client.post(
        "/search",
        json={
            "user_id": "test",
            "repo": "",
            "query": case.query,
            "top_k": case.top_k,
        },
    )
    check(response.status_code == 200, response.text)
    return [SearchHit(row["id"], row["content"], row["score"]) for row in response.json()["data"]]


def http(path: Path, case: Probe, arm: str, repeats: int) -> Record:
    """独立库调用真实本机 HTTP 入口，裸跑复核与采样不带任何拦截。"""
    policy = case.policy(arm)
    with (
        closing(CodingMemory(path, policy=policy)) as mem,
        TestClient(create_app(mem, "local"), headers={"X-Api-Key": "local"}) as client,
    ):
        features = client.get("/status").json()["features"]
        check(features == {name: getattr(policy, name) for name in FEATURES}, "HTTP 开关错误")
        for index, text in enumerate(case.texts):
            response = client.post(
                "/add",
                json={
                    "request_id": str(index),
                    "user_id": "test",
                    "session_id": "s",
                    "repo": "",
                    "messages": [{"role": "user", "content": text}],
                },
            )
            check(response.status_code == 200 and response.json()["success"] is True, response.text)
        refs = sources(mem, case)
        with (
            patch.object(retrieval, "build_hits", wraps=evidence_pack.build_hits) as capture,
            observe(case, bool(policy.evidence_sets), refs) as stats,
        ):
            hits = _search(client, case)
        check(capture.call_count == 1 and capture.call_args.args[5] == policy, "未按预期策略装包")
        stats["seeds"] = [refs[c][0] for c in capture.call_args.args[2]]
        stats["features"] = features
        check(_search(client, case) == hits, "无观测复跑不一致")
        elapsed = []
        for _ in range(repeats):
            start = perf_counter_ns()
            actual = _search(client, case)
            elapsed.append(round((perf_counter_ns() - start) / 1e6, 4))
            check(actual == hits, "热检索不稳定")
    return {**stats, **audit(case, hits, refs), "hot_ms": elapsed}


def module_run(mem: CodingMemory, case: Probe, arm: str, order: tuple[int, ...]) -> Record:
    """固定所有原件与非并列分数。03 模拟末端删除必要前提。"""
    refs = sources(mem, case)
    keys = {key: cid for cid, (key, _) in refs.items()}
    ids = [keys[i] for i in order]
    ranks = {cid: 1 - i / 20 for i, cid in enumerate(ids)}
    receipts: list[Delivery] = []
    policy = case.policy(arm)
    with observe(case, bool(policy.evidence_sets), refs) as stats:
        hits = evidence_pack.build_hits(
            mem.store,
            "test",
            ids,
            ranks,
            case.top_k,
            policy,
            query=case.query,
            receipts=receipts,
            allowed_ids=frozenset(ids),
        )
    check([k for k, _ in stats["pool"]] == list(order), "模块候选顺序变化")
    check(len(receipts) == policy.evidence_sets, "03 回执缺失")
    if receipts:
        receipt = receipts[0]
        check(tuple(hits) == receipt.revalidate(hits), "末端核对不一致")
        stats["selected"] = [refs[c][0] for c in receipt.selected]
        stats["after_drop"] = {
            str(i): [
                refs[h.id][0] for h in receipt.revalidate([v for v in hits if v.id != keys[i]])
            ]
            for i in case.required[1:]
        }
    return {**stats, **audit(case, hits, refs)}


def latency(times: list[float]) -> Record:
    """按最近秩报告无拦截热检索，仅供诊断。"""
    samples = sorted(times)
    return {
        "n": len(times),
        **{
            f"p{q}": samples[math.ceil(q * len(times) / 100) - 1] if times else None
            for q in (50, 95)
        },
    }
