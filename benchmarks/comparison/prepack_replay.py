"""在固定合成开发库上比较交付后和装包前的本机 8B 提示排序。"""

import asyncio
import json
import sys
from time import perf_counter
from typing import Any

import httpx

from benchmarks.comparison.dev_cases import corpus
from benchmarks.comparison.embedding import LocalEmbedding
from benchmarks.comparison.extraction import rerank
from benchmarks.comparison.light_rank import rank
from dmsa.errors import ConsoleError
from dmsa.memory import AsOf, CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.prepack_trial import Window, window


async def evaluate(
    user: int, model: LocalEmbedding, client: httpx.AsyncClient, light: bool = False
) -> list[dict[str, Any]]:
    """模型只看合成文本，拒绝非法排列，失败时重新查询原排序。"""
    docs, cases = corpus(user)
    policy = SearchPolicy(scope_revision=1, support_state=1, cjk_bigrams=True, max_tokens=1200)
    memory = CodingMemory(":memory:", policy=policy, embedder=model)
    scope = f"dev-{user}"
    rows = []
    try:
        for i, doc in enumerate(docs, 1):
            memory.add(f"d{i}", scope, f"s{i}", [SourceMessage("user", doc)])
        ids = {
            r[0]: docs.index(r[1]) + 1
            for r in memory.store.db.execute("SELECT id,text FROM chunks")
        }
        for j, item in enumerate(cases):
            arms: tuple[str, ...] = ("control", "light") if light else ("control", "post", "pre")
            for arm in arms:
                stats = {"calls": 0, "tokens": 0}
                plan = Window(12)
                at = AsOf(revision=item.revision)
                start = perf_counter()
                with window(plan):
                    hits = memory.search_as_of(item.query, scope, 5, at).hits
                before = [ids[h.id] for h in hits]
                state = "skipped"
                if arm == "post" or (arm in ("pre", "light") and plan.state == "captured"):
                    texts = [h.content for h in hits] if arm == "post" else list(plan.texts)
                    try:
                        order = await asyncio.wait_for(
                            asyncio.to_thread(rank, item.query, texts, stats)
                            if arm == "light"
                            else rerank(client, item.query, texts, stats),
                            timeout=30,
                        )
                        if arm == "post":
                            hits = type(hits)(hits[k] for k in order)
                            state = "post"
                        else:
                            plan.permutation = tuple(order)
                            plan.state = "ready"
                            with window(plan):
                                hits = memory.search_as_of(item.query, scope, 5, at).hits
                            state = plan.state
                    except (
                        httpx.HTTPError,
                        ConsoleError,
                        ValueError,
                        TimeoutError,
                        KeyError,
                        TypeError,
                    ):
                        state = "fallback"
                        hits = memory.search_as_of(item.query, scope, 5, at).hits
                delivery = [ids[h.id] for h in hits]
                rows.append(
                    {
                        "user": user,
                        "case": j,
                        "arm": arm,
                        "targets": item.targets,
                        "delivery": delivery,
                        "before": before,
                        "state": state,
                        "ms": (perf_counter() - start) * 1000,
                        **stats,
                    }
                )
    finally:
        memory.close()
    return rows


async def replay(light: bool = False) -> list[dict[str, Any]]:
    """固定本机服务、同一套权重和检索预算。"""
    model = LocalEmbedding("qwen3-onnx", 30)
    rows = []
    async with httpx.AsyncClient(trust_env=False, timeout=30) as client:
        for user in range(10):
            rows.extend(await evaluate(user, model, client, light))
    return rows


if __name__ == "__main__":
    sys.stdout.write(
        json.dumps(
            {"official_score": None, "rows": asyncio.run(replay(sys.argv[1:] == ["--light"]))}
        )
        + "\n"
    )
