"""利用已完成横评的原始证据和字段，固定生成输入做配对回放。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
from functools import partial
from pathlib import Path

import httpx

from benchmarks.comparison.embedding import CHAT, digest
from benchmarks.comparison.evaluate import score
from benchmarks.comparison.field_search import select_hits, text_of
from benchmarks.comparison.retrieval import RetrievalAdapter
from dmsa.console.comparison.evidence import visible
from dmsa.console.comparison.store import Json
from dmsa.memory import SearchHit


async def replay(
    db: sqlite3.Connection, exp: str, output: Path, revision_only: bool = False
) -> None:
    """旧结果只读，按题共享完全相同的生成输入。"""
    runs = {
        json.loads(s)["connection"]["retrieval"].get("adaptive_schema", "off"): (r, json.loads(s))
        for r, s in db.execute(
            "select id,snapshot from runs where experiment_id=? and status='completed'", (exp,)
        )
    }
    aid, cfg = runs["off"]
    bid, bcfg = runs["rank"]
    split = cfg["evaluation"]["split_id"]
    assert cfg["evaluation"] == bcfg["evaluation"]
    assert digest(CHAT, 30) == cfg["answer_digest"] == bcfg["answer_digest"]
    ev = json.loads(
        db.execute("select evaluator from experiments where id=?", (exp,)).fetchone()[0]
    )
    assert ev["answer_model"] == CHAT
    cases = {
        i: json.loads(s)
        for i, s in db.execute(
            "select case_id,body from samples where split_id=? order by position", (split,)
        )
    }
    a, b = (
        {
            i: json.loads(d)
            for i, d in db.execute(
                "select case_id,detail from results where run_id=? and status='success'", (r,)
            )
        }
        for r in (aid, bid)
    )
    assert a.keys() == b.keys() == cases.keys()
    k = cfg["default_params"]["top_k"]
    print(exp, split, len(cases), flush=True)
    done = set()
    if output.exists():
        for line in output.read_text("utf8").splitlines():
            entry = json.loads(line)
            if (
                ("E" in entry) != revision_only
                or entry["experiment"] != exp
                or entry["split"] != split
                or entry["case"] not in cases
            ):
                raise ValueError("回放记录与指定题集不一致")
            done.add(entry["case"])
    with output.open("a", encoding="utf8") as out:
        async with httpx.AsyncClient(timeout=240, trust_env=False) as client:
            for i, case in cases.items():
                if i in done:
                    continue
                row: Json = {"case": i, "experiment": exp, "split": split}
                cache: dict[tuple[tuple[str, ...], tuple[int, ...]], Json] = {}
                for label, x in (("A", a[i]), ("B", b[i])):
                    cache.setdefault(
                        (tuple(x["retrieved_memories"]), tuple(x["audit"]["origins"])), x
                    )
                    row[label] = summary(x)
                turns, idx, sessions, _ = visible(case)
                memory = RetrievalAdapter(cfg, client)
                ns = a[i]["namespace"]
                day = case.get("context", {}).get("as_of")
                try:
                    await memory.ingest(
                        ns, turns, {"indices": idx, "sessions": sessions, "as_of": day}
                    )
                    assert memory.memory
                    positions = memory.positions.copy()
                    hits = []
                    for pos, text in zip(
                        a[i]["audit"]["origins"], a[i]["retrieved_memories"], strict=True
                    ):
                        cid = next(key for key, value in positions.items() if value == pos)
                        hits.append(SearchHit(cid, text, 0))
                    for label in ("E",) if revision_only else ("C", "D"):
                        log: Json = {"messages": b[i]["audit"]["conditions"]["messages"]}

                        probe = partial(memory.memory.search, user_id=ns, top_k=k, valid_at=day)
                        chosen = select_hits(
                            case["query"],
                            hits,
                            positions,
                            log,
                            day,
                            k,
                            probe if label != "C" else None,
                            revision=label == "E",
                        )
                        texts = [text_of(h) for h in chosen]
                        origins = [positions[h.id] for h in chosen]
                        key = (tuple(texts), tuple(origins))
                        reused = key in cache
                        if not reused:
                            cache[key] = await score(client, ev, case, texts, {}, origins)
                        row[label] = {
                            **summary(cache[key]),
                            "cached": reused,
                            "origins": origins,
                            "revisions": log.get("revisions", []),
                            **{t: log[t] for t in ("changed", "added", "probes", "new_candidates")},
                        }
                finally:
                    await memory.reset(ns)
                print(json.dumps(row), file=out, flush=True)


def summary(result: Json) -> Json:
    """仅导出指标，不复制原文。"""
    return {
        "f1": result["scores"]["f1"],
        "passed": result["passed"],
        "first": 1 in result["evidence_ranks"],
        "recall": result["dimensions"]["recall"],
        "stale": result["stale_retrieved"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--revision-only", action="store_true")
    parser.add_argument("database", type=Path)
    parser.add_argument("experiment")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        asyncio.run(replay(connection, args.experiment, args.output, args.revision_only))
