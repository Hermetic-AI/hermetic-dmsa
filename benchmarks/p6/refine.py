"""固定 P6 v1 题集、模型、语义审计与历史短答，逐项回放编译和关系校验。"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from benchmarks.comparison.embedding import CHAT, digest
from benchmarks.comparison.revision_graph import verified_view
from benchmarks.p6.control import read
from benchmarks.p6.run import OUT, SHA, answer, cases, normalize
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

DEST = OUT.parent / "p6-compiled"
MODES = ("P3.2", "P3.3")


def replay(case: Json, source: Json, control: Json) -> Json:
    """标签只在选择证据与答题之后用于评分。"""
    audit = source["audit"]
    texts = case["texts"]
    result = {**source, "all": control["all"]}
    cache = {tuple(result[g]["keep"]): (result[g]["prediction"], g) for g in ("all", "P2", "P3")}
    for label in MODES:
        trace: Json = {}
        start = time.perf_counter()
        hidden = verified_view(case["query"], texts, None, audit, trace, label == "P3.3")
        ms = (time.perf_counter() - start) * 1000
        kept = tuple(k for k in texts if k not in hidden)
        if not kept:
            raise ConsoleError("不能清空证据")
        if kept in cache:
            pred, reused = cache[kept]
        else:
            pred = answer(case["query"], [texts[p] for p in kept])
            cache[kept] = (pred, label)
            reused = ""
        gold = set(case["keep"])
        result[label] = {
            "keep": list(kept),
            "trace": trace,
            "ms": ms,
            "reused": reused,
            "prediction": pred,
            "correct": normalize(pred) == normalize(case["gold"]),
            "exact": set(kept) == gold,
            "lost": bool(gold - set(kept)),
            "noise": bool(set(kept) - gold),
        }
    return result


def fingerprint(paths: list[Path]) -> str:
    """复用旧运行器的字节摘要口径。"""
    return hashlib.sha256(b"".join(p.read_bytes() for p in paths)).hexdigest()


def main() -> None:
    """单独落盘，历史基线只读。"""
    data = cases()
    source = read(OUT / "paired.jsonl")
    base = read(OUT / "control.jsonl")
    engine = Path(__file__).parent.parent / "comparison"
    protocol = fingerprint(
        [
            Path(__file__).with_name("run.py"),
            engine / "semantic_revision.py",
            engine / "field_revision.py",
        ]
    )
    version = fingerprint(
        [
            Path(__file__),
            engine / "condition_program.py",
            engine / "revision_graph.py",
            OUT / "paired.jsonl",
            OUT / "control.jsonl",
        ]
    )
    model = digest(CHAT, 30)
    if len(data) != len(source) or len(data) != len(base):
        raise ConsoleError("题数不一致")
    for c, s, b in zip(data, source, base, strict=True):
        for row in (s, b):
            if (row["model"], row["sha"], row["protocol"], row["id"]) != (
                model,
                SHA,
                protocol,
                c["id"],
            ):
                raise ConsoleError("基线不匹配")
    DEST.mkdir(parents=True, exist_ok=True)
    out = DEST / "paired.jsonl"
    done = read(out) if out.exists() else []
    if [d["id"] for d in done] != [c["id"] for c in data[: len(done)]] or any(
        d["version"] != version for d in done
    ):
        raise ConsoleError("续跑记录不匹配")
    with out.open("a", encoding="utf8") as handle:
        for case, old, ref in list(zip(data, source, base, strict=True))[len(done) :]:
            row = replay(case, old, ref)
            row["version"] = version
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()


if __name__ == "__main__":
    main()
