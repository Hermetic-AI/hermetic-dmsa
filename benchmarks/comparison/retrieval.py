"""隔离的新版本横评执行器。所有策略只存在于单题独立实例。"""

from __future__ import annotations

import asyncio
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

from benchmarks.comparison.adapters import BaseMemoryAdapter
from benchmarks.comparison.answer_evidence import CHECK, DIRECT, verify
from benchmarks.comparison.condition_options import collect, rank
from benchmarks.comparison.embedding import CHAT, LocalEmbedding, digest
from benchmarks.comparison.extraction import extract, message, rerank, revoked
from benchmarks.comparison.field_search import select_hits, text_of
from dmsa.console.comparison.profiles import CONDITIONS, profile
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.memory import (
    CodingMemory,
    SearchHit,
    SearchPolicy,
    SourceMessage,
    capture_search,
    retrieval_trial,
)
from dmsa.memory.coding import alias_trial
from dmsa.memory.coding.prepack_trial import Window, window


class RetrievalAdapter(BaseMemoryAdapter):
    """运行冻结策略，逐题记录原件映射、各通道召回和最终交付。"""

    def __init__(self, config: Json, client: httpx.AsyncClient) -> None:
        """不在注册或读取时连接模型。"""
        self.options = profile(config["connection"]["retrieval"])
        self.params = config["default_params"]
        self.client = client
        self.memory: CodingMemory | None = None
        self.folder: tempfile.TemporaryDirectory[str] | None = None
        self.model: LocalEmbedding | None = None
        self.origins: list[int] = []
        self.positions: dict[str, int] = {}
        self.audit: Json = {
            "requested": self.options,
            "effective": None,
            "extraction": {"calls": 0, "tokens": 0, "rejected": 0, "facts": []},
            "rerank": {"calls": 0, "tokens": 0},
            "stages": [],
            "models": {},
        }
        self.expected = config.get("execution_models")
        self.day: str | None = None

    async def health(self) -> bool:
        """构造真实模型和数据库，错误由执行器记录。"""
        opts = self.options
        timeout = self.params.get("timeout_sec", 30)
        models = self.audit["models"]
        if opts["embedding"] != "off":
            self.model = await asyncio.to_thread(LocalEmbedding, opts["embedding"], timeout)
            models["embedding"] = self.model.fingerprint
        if (
            opts["reranker"] != "off"
            or opts["extraction"] in ("llm", "cascade")
            or CONDITIONS.keys() & opts.keys()
        ):
            models[CHAT] = await asyncio.to_thread(digest, CHAT, timeout)
        if self.expected is not None and self.expected != models:
            raise ConsoleError("model fingerprint changed")
        if opts["extraction"] in ("none", "oracle"):
            self.audit["effective"] = {"extraction": opts["extraction"]}
            return True
        policy = SearchPolicy(
            **opts["features"],
            cjk_bigrams=opts["lexical"].startswith("cjk23"),
            dense_only=self.model is not None and opts["fusion"] == "off",
            dense_weight=1.0 if self.model else 0.0,
            max_tokens=1200,
        )
        path = ":memory:"
        if opts["rsi"] == "shadow":
            self.folder = tempfile.TemporaryDirectory(prefix="dmsa-shadow-")
            path = str(Path(self.folder.name) / "case.sqlite")
        self.memory = CodingMemory(path, policy=policy, embedder=self.model)
        self.audit["effective"] = {
            **opts,
            "policy": asdict(self.memory.policy),
            "top_k": self.params.get("top_k", 5),
            "dimension": self.model.dimension if self.model else 0,
        }
        return True

    async def ingest(self, namespace: str, turns: list[Any], meta: Json) -> None:
        """只接收授权消息和原始下标，无答案及评分信息。"""
        await self.health()
        self.day = meta.get("as_of")
        originals = set()
        if not self.memory:
            self.raw = {"count": 0}
            return
        sessions: dict[int, list[tuple[SourceMessage, int]]] = {}
        removed = revoked(turns)
        self.audit["revoked"] = [meta["indices"][i] for i in sorted(removed)]
        stats = self.audit["extraction"]
        for i, turn in enumerate(turns):
            if i in removed:
                continue
            pos = meta["indices"][i]
            msg = message(turn)
            batch = sessions.setdefault(meta["sessions"][i], [])
            if msg.role == "user":
                originals.add((meta["sessions"][i], len(batch)))
            batch.append((msg, pos))
            facts = await extract(
                self.client,
                msg,
                self.options["extraction"],
                stats,
                pos,
                turn if isinstance(turn, dict) else {},
            )
            for fact, record in facts:
                stats["facts"].append(record)
                batch.append((fact, pos))
        for index, rows in sessions.items():
            key = f"s{index}"
            with retrieval_trial(protect=self.options["lexical"].startswith("cjk23-")):
                await asyncio.to_thread(self.memory.add, key, namespace, key, [m for m, _ in rows])
            db = self.memory.store.db
            if CONDITIONS.keys() & self.options.keys():
                for ordinal, (original, pos) in enumerate(rows):
                    if (index, ordinal) in originals:
                        await asyncio.to_thread(
                            collect,
                            self.memory,
                            namespace,
                            key,
                            ordinal,
                            pos,
                            original.content,
                            self.options,
                            self.audit,
                        )
            for cid, ordinal in db.execute(
                "SELECT c.id,m.ordinal FROM chunks c JOIN messages m "
                "ON c.message_id=m.id WHERE c.request_id=?",
                (key,),
            ):
                self.positions[cid] = rows[ordinal][1]
        self.audit["sources"] = self.positions
        self.audit["chunks"] = self.memory.store.db.execute(
            "SELECT count(*) FROM chunks"
        ).fetchone()[0]
        if self.model:
            self.audit["vectors"] = self.memory.store.db.execute(
                "SELECT count(*) FROM vectors WHERE fingerprint=?",
                (self.memory.retriever.fingerprint,),
            ).fetchone()[0]
            if self.audit["vectors"] != self.audit["chunks"] or (
                sessions and not self.audit["vectors"]
            ):
                raise ConsoleError("incomplete vector index")
        self.raw = {"count": self.audit["chunks"], "vectors": self.audit.get("vectors", 0)}

    def _search(self, namespace: str, query: str, k: int) -> list[SearchHit]:
        assert self.memory
        lexical = self.options["lexical"]
        joint = lexical == "cjk23-joint"
        with (
            retrieval_trial(protect=lexical.startswith("cjk23-"), grouped=joint, temporal=joint),
            capture_search() as logs,
        ):
            if self.folder:
                result = IntegratedRSI(self.memory).search(query, namespace, k, valid_at=self.day)
                self.audit["rsi"] = {k: result[k] for k in ("policy_version", "trace_id")}
                hits = [SearchHit(**row) for row in result["data"]]
            else:
                hits = self.memory.search(query, namespace, k, valid_at=self.day)
        self.audit["stages"] = [
            {"stage": e.stage, "count": len(e.ids), "ids": e.ids[:40], "reason": e.reason}
            for log in logs
            for e in log
        ]
        if self.model:
            self.audit["query_vectors"] = self.model.queries
            if not self.model.queries or (
                self.positions
                and not any(e.stage == "rank.dense" and e.ids for log in logs for e in log)
            ):
                raise ConsoleError("missing dense retrieval")
        return hits

    async def search(self, namespace: str, query: str, params: Json) -> list[str]:
        """重排仅改变授权证据的次序，不破坏成组交付和预算。"""
        if not self.memory:
            return []

        async def lookup() -> list[SearchHit]:
            token = alias_trial.enabled.set(
                self.options["reranker"] == DIRECT or alias_trial.enabled.get()
            )
            try:
                return await asyncio.to_thread(self._search, namespace, query, params["top_k"])
            finally:
                alias_trial.enabled.reset(token)

        if self.options["reranker"] == "qwen3-8b-pre":
            plan = Window(12)
            stats = self.audit["rerank"]
            with window(plan):
                hits = await lookup()
            if plan.state == "captured":
                try:
                    order = await asyncio.wait_for(
                        rerank(self.client, query, list(plan.texts), stats),
                        timeout=self.params.get("timeout_sec", 30),
                    )
                    plan.permutation = tuple(order)
                    plan.state = "ready"
                except (
                    ConsoleError,
                    httpx.HTTPError,
                    ValueError,
                    KeyError,
                    TypeError,
                    TimeoutError,
                ):
                    plan.state = "fallback"
                if plan.state == "ready":
                    with window(plan):
                        hits = await lookup()
                else:
                    hits = await lookup()
            stats.update(
                state=plan.state,
                groups=len(plan.groups),
                changed=plan.state == "applied"
                and plan.permutation != tuple(range(len(plan.groups))),
            )
        else:
            hits = await lookup()
        if self.options["reranker"] in (CHECK, DIRECT):
            hits = await verify(
                self.client,
                query,
                hits,
                lookup,
                self.audit,
                direct=self.options["reranker"] == DIRECT,
            )
        mode = self.options.get("adaptive_schema")
        refinements=("compiled","verified","domain","layers")
        if mode in ("aware", "recall", "revision", "semantic", *refinements):

            def probe(phrase: str) -> list[SearchHit]:
                assert self.memory
                return self.memory.search(phrase, namespace, params["top_k"], valid_at=self.day)

            hits = await asyncio.to_thread(
                select_hits,
                query,
                hits,
                self.positions,
                self.audit.setdefault("conditions", {"messages": []}),
                self.day,
                params["top_k"],
                probe if mode != "aware" else None,
                revision=mode == "revision",
                semantic=mode == "semantic",
                refinement=mode if mode in refinements else None,
            )
        texts = [text_of(h) for h in hits]
        order = list(range(len(hits)))
        if self.options.get("adaptive_schema") == "rank":
            order = rank(query, [self.positions.get(hit.id) for hit in hits], texts, self.audit)
        if self.options["reranker"] == "qwen3-8b":
            depth = min(20, len(texts))
            ranking = await rerank(self.client, query, texts[:depth], self.audit["rerank"])
            self.audit["rerank"]["changed"] = ranking != order[:depth]
            order[:depth] = ranking
        ids = [hits[i].id for i in order]
        self.origins = [self.positions.get(cid, 0) for cid in ids]
        self.audit.update(delivery=ids, origins=self.origins)
        result = [texts[i] for i in order]
        self.raw = {"memories": result}
        return result

    async def reset(self, namespace: str) -> None:
        """包括失败场景在内，清理单题临时库。"""
        if self.memory:
            self.memory.close()
        if self.folder:
            self.folder.cleanup()
