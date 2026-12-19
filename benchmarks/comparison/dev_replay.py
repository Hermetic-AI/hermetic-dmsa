"""固定开发组配对回放。只输出组内序号和诊断统计。"""

import json
import re
import sys
from dataclasses import asdict, replace
from time import perf_counter
from typing import Any

from benchmarks.comparison.dev_cases import corpus
from benchmarks.comparison.embedding_trial import ExperimentalEmbedding
from benchmarks.comparison.evidence_trial import decide
from benchmarks.comparison.paired_dev import paired
from dmsa.errors import DMSAError
from dmsa.memory import (
    AsOf,
    CodingMemory,
    SearchPolicy,
    SourceMessage,
    capture_search,
    retrieval_trial,
)
from dmsa.memory.coding import alias_trial
from dmsa.memory.coding.recall import dense_scan_scores


class ObservedModel(ExperimentalEmbedding):
    """只保留本次查询向量，以复算分差。"""

    last: tuple[float, ...] = ()

    def embed_query(self, text: str) -> list[float]:
        """模型调用保持原样。"""
        vec = super().embed_query(text)
        self.last = tuple(vec)
        return vec


def run_user(
    user: int,
    model: ObservedModel,
    arms: tuple[str, ...] = ("control", "protect", "grouped", "temporal", "joint"),
) -> list[dict[str, Any]]:
    """独立数据库禁止跨用户缓存，配对各组共享同一份写入。"""
    docs, cases = corpus(user)
    scope = f"dev-{user}"
    policy = SearchPolicy(scope_revision=1, support_state=1, cjk_bigrams=True, max_tokens=1200)
    memory = CodingMemory(":memory:", policy=policy, embedder=model)
    rows = []
    try:
        for i, doc in enumerate(docs, 1):
            memory.add(f"d{i}", scope, f"s{i}", [SourceMessage("user", doc)])
        ids = {
            r[0]: docs.index(r[1]) + 1
            for r in memory.store.db.execute("SELECT id,text FROM chunks")
        }
        for j, item in enumerate(cases):
            at = AsOf(revision=item.revision)

            for arm in arms:

                def search(
                    q: str, cutoff: AsOf = at, experiment: str = arm
                ) -> list[tuple[int, str]]:
                    selected = policy
                    if experiment == "adaptive":
                        exact = bool(
                            re.search(r"[a-zA-Z]+[-_/.:][a-zA-Z0-9]+|[Ａ-Ｚ]+－[０-９]+", q)
                        )
                        selected = replace(policy, dense_weight=0.5 if exact else 1.5)
                    token = alias_trial.enabled.set(experiment == "aliases")
                    try:
                        hits = memory.search_as_of(q, scope, 5, cutoff, policy=selected)
                    finally:
                        alias_trial.enabled.reset(token)
                    return [(ids[h.id], docs[ids[h.id] - 1]) for h in hits.hits]

                with retrieval_trial(
                    segment=arm == "segment",
                    protect=arm in ("protect", "joint"),
                    grouped=arm in ("grouped", "joint"),
                    temporal=arm in ("temporal", "joint"),
                ):
                    start = perf_counter()
                    calls = model.queries
                    model.last = ()
                    pairs = []
                    scores: list[float] = []
                    try:
                        with capture_search() as logs:
                            pairs = search(item.query)
                        elapsed = perf_counter() - start
                        if model.last:
                            scores = [
                                score
                                for _, score in dense_scan_scores(
                                    memory.store, scope, model.fingerprint, model.last, policy, at
                                )
                            ]
                        decision = decide(item.query, pairs, search)
                    except DMSAError:
                        elapsed = perf_counter() - start
                        decision = decide(item.query, [], failed=True)
                    delivery = [k for k, _ in pairs]
                    rows.append(
                        dict(
                            user=user,
                            case=j,
                            arm=arm,
                            category=item.group,
                            targets=item.targets,
                            invalid=item.invalid,
                            revision=item.revision,
                            delivery=delivery,
                            ranks={
                                event.stage: [ids[key] for key in event.ids if key in ids]
                                for log in logs
                                for event in log
                                if event.stage.startswith("rank.")
                            },
                            reasons=[e.reason for log in logs for e in log if e.reason],
                            future=sum(k > item.revision for k in delivery),
                            overlap=[len(set(item.query) & set(raw)) for _, raw in pairs],
                            top_cosine=scores[0] if scores else None,
                            gap=scores[0] - scores[1] if len(scores) > 1 else None,
                            ms=elapsed * 1000,
                            calls=model.queries - calls,
                            **asdict(decision),
                        )
                    )
        return rows
    finally:
        memory.close()


def summarize(rows: list[dict[str, Any]]) -> dict[str, int]:
    """多证据题要求全到齐，拒答模拟只统计可判定且服务正常的问题。"""
    known = [r for r in rows if r["targets"]]
    covered = [r for r in rows if r["state"] not in ("unavailable", "unassessed")]
    return dict(
        n=len(rows),
        known=len(known),
        first=sum(bool(set(r["delivery"][:1]) & set(r["targets"])) for r in known),
        complete=sum(set(r["targets"]) <= set(r["delivery"]) for r in known),
        invalid_first=sum(bool(set(r["delivery"][:1]) & set(r["invalid"])) for r in rows),
        off_target=sum(len(set(r["delivery"]) - set(r["targets"])) for r in rows),
        future=sum(r["future"] for r in rows),
        absent=sum(not r["targets"] for r in covered),
        unsupported=sum(not r["targets"] and r["state"] == "supported" for r in covered),
        assessable=sum(bool(r["targets"]) for r in covered),
        rejected=sum(bool(r["targets"]) and r["state"] != "supported" for r in covered),
        wrong_source=sum(
            r["state"] == "supported"
            and bool(r["targets"])
            and not set(r["evidence"]) <= set(r["targets"])
            for r in covered
        ),
        **{
            state: sum(r["state"] == state for r in rows)
            for state in ("conflict", "unavailable", "unassessed")
        },
    )


def replay() -> dict[str, Any]:
    """生成不含原文的本地开发报告。"""
    model = ObservedModel()
    rows = [r for user in range(10) for r in run_user(user, model)]
    return {
        "official_score": None,
        "model": model.fingerprint,
        "summary": {
            arm: summarize([r for r in rows if r["arm"] == arm])
            for arm in sorted({r["arm"] for r in rows})
        },
        "template_pairs": {
            arm: paired(rows, arm, by_template=True)
            for arm in ("protect", "grouped", "temporal", "joint")
        },
        "paired": {arm: paired(rows, arm) for arm in ("protect", "grouped", "temporal", "joint")},
        "rows": rows,
    }


def task_replay(variant: str = "tasks") -> dict[str, Any]:
    """只改变一个实验项，保持原混合策略和原文不变。"""
    rows = []
    models = {}
    for arm in ("control", variant):
        model = ObservedModel(tasks=arm == "tasks")
        models[arm] = model.fingerprint
        for user in range(10):
            rows.extend(run_user(user, model, (arm,)))
    return {
        "official_score": None,
        "models": models,
        "rows": rows,
        "paired": paired(rows, variant),
        "summary": {a: summarize([r for r in rows if r["arm"] == a]) for a in models},
    }


if __name__ == "__main__":
    sys.stdout.write(
        json.dumps(
            task_replay(sys.argv[1][2:])
            if sys.argv[1:] in (["--tasks"], ["--segment"], ["--adaptive"], ["--aliases"])
            else replay(),
            ensure_ascii=False,
        )
        + "\n"
    )
