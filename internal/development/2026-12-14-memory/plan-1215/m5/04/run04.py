"""在两个独立临时库执行成对 Add/Search，保留原始返回和计时样本。"""

import argparse
import hashlib
import json
import platform
import sqlite3
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from audit04 import ARMS, Pair, audit, controls, summarize
from cases04 import Case, cases, check

import dmsa
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.kernel.span_boundaries import comparable, fields
from dmsa.memory.kernel.support_locate import _locate_verified

HERE = Path(__file__).resolve().parent
FROZEN = "975ced550df7a18c621ccb47b75453df553f4b2ddfe236acefc5ff2f11b5bda4"


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _verify() -> str:
    root = Path("src/dmsa")
    check(Path(dmsa.__file__).resolve() == (root / "__init__.py").resolve(), "wrong package")
    files = {p.as_posix(): _digest(p.read_bytes()) for p in root.rglob("*.py")}
    digest = _digest("".join(f"{v}  {k}\n" for k, v in sorted(files.items())).encode())
    check(len(files) == 327 and digest == FROZEN, "M4 product drift")
    return digest


def _inject(memory: CodingMemory, case: Case, chunks: list[tuple[int, int]]) -> None:
    db = memory.store.db
    fault = case.fault
    if fault == "clear":
        memory.delete_scope("u")
        check(not db.execute("SELECT 1 FROM chunks WHERE user_id='u'").fetchone(), "clear failed")
        return
    if fault in ("head", "middle", "tail"):
        start = chunks[{"head": 0, "middle": 1, "tail": -1}[fault]][0]
        changed = db.execute(
            "UPDATE memory_stats SET evicted=1 WHERE user_id='u' AND evicted=0 AND chunk_id IN "
            "(SELECT id FROM chunks WHERE user_id='u' AND start=?)",
            (start,),
        )
    elif fault == "missing":
        changed = db.execute("DELETE FROM chunks WHERE user_id='u' AND start=?", (chunks[-1][0],))
    elif fault == "overlap":
        start = chunks[1][0]
        check(start < chunks[0][1] and case.text[start] != "!", "no overlap")
        changed = db.execute(
            "UPDATE chunks SET text='!'||substr(text,2) WHERE user_id='u' AND start=?", (start,)
        )
    elif fault == "version":
        changed = db.execute(
            "UPDATE source_bindings SET revision=2 WHERE user_id='u' AND revision=1"
        )
    elif fault == "original":
        changed = db.execute(
            "UPDATE messages SET content=replace(content,'650','950') "
            "WHERE user_id='u' AND content LIKE '%650%'"
        )
    elif fault == "digest":
        changed = db.execute("UPDATE source_bindings SET digest=? WHERE user_id='u'", ("a" * 64,))
    else:
        check(fault == "unbound", "unknown injection")
        changed = db.execute("DELETE FROM source_bindings WHERE user_id='u'")
    check(changed.rowcount == 1, case.name + " fault not isolated")
    db.commit()


def _prepare(mem: CodingMemory, case: Case) -> list[tuple[int, int]]:
    source = SourceMessage("user", case.text)
    check(mem.add("r", "u", "s", [source]) == 1, "unexpected revision")
    for user, repo in (("other", ""), ("u", "other")):
        decoy = SourceMessage("user", case.text.replace(case.needs["exception"], "OUT_OF_SCOPE"))
        mem.add("r", user, "s", [decoy], repo=repo)
    db = mem.store.db
    rows = db.execute(
        "SELECT start,end,text FROM chunks WHERE user_id='u' ORDER BY start"
    ).fetchall()
    chunks = [(int(a), int(b)) for a, b, _ in rows]
    check(
        bool(rows) and all(case.text[a:b] == body for a, b, body in rows), case.name + " bad chunks"
    )
    if case.name.startswith("cross"):
        check(chunks == [(0, 198), (198, 395), (395, 400)], "chunk drift")
    if case.fault:
        _inject(mem, case, chunks)
    return chunks


def _run(case: Case, repeats: int, index: int) -> Pair:
    with TemporaryDirectory(prefix="m5-span04-") as tmp, ExitStack() as stack:
        memories = {}
        reference: list[tuple[int, int]] = []
        for switch, arm in enumerate(ARMS):
            policy = case.policy(switch)
            mem = CodingMemory(Path(tmp) / arm, policy=policy)
            stack.callback(mem.close)
            check(
                mem.policy == policy and replace(mem.policy, source_span=0) == case.policy(0),
                "policy mismatch",
            )
            chunks = _prepare(mem, case)
            if switch:
                check(chunks == reference, "different chunk layout")
            reference = chunks
            memories[arm] = mem

        answers = {}
        for arm, db in memories.items():
            hits = db.search(case.query, "u", 1)
            answers[arm] = audit(case, [h.content for h in hits])
        if case.group == "normal":
            for turn in range(3 + repeats):
                for arm in ARMS if (turn + index) % 2 == 0 else ARMS[::-1]:
                    db = memories[arm]
                    start = perf_counter_ns()
                    hits = db.search(case.query, "u", 1)
                    duration = perf_counter_ns() - start
                    check([h.content for h in hits] == answers[arm].hits, case.name + " unstable")
                    if turn >= 3:
                        answers[arm].hot_ns.append(duration)
        return Pair(case, _digest(case.text.encode()), case.required(), reference, answers)


def _diagnose(case: Case) -> dict[str, object]:
    """仅对未损坏的公开输入做模块诊断，结果不参与计分。"""
    result = _locate_verified(case.text, case.query, "diagnostic", 1, len(case.text))
    return {
        "query_fields": sorted(fields(comparable(case.query))),
        "target_fields": sorted(fields(comparable(case.needs["target"]))),
        "reason": result.reason,
        "location": [result.start, result.end] if result.complete else None,
    }


def main() -> None:
    """从工程根运行，默认在本目录写入结果文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=15)
    parser.add_argument("--output", type=Path, default=HERE / "results.json")
    args = parser.parse_args()
    check(args.repeats >= 1, "invalid repeats")
    destination = Path(args.output).resolve()
    check(destination.suffix == ".json" and destination.parent == HERE, "use a local JSON path")
    digest = _verify()
    inputs = cases()
    controls(next(c for c in inputs if c.name == "cross"))
    pairs = [_run(c, args.repeats, i) for i, c in enumerate(inputs)]
    check(digest == _verify(), "product changed")
    data = {
        "official_score": None,
        "product_sha256": digest,
        "scripts": {p.name: _digest(p.read_bytes()) for p in sorted(HERE.glob("*.py"))},
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "os": platform.platform(),
        "top_k": 1,
        "base_policies": {arm: asdict(inputs[0].policy(i)) for i, arm in enumerate(ARMS)},
        "overrides": "size/overlap/chars/tokens -> chunk_size/chunk_overlap/max_chars/max_tokens",
        "timing": {"warm": 3, "repeats": args.repeats, "group": "normal", "unit": "ns"},
        "summary": summarize(pairs),
        "module_diagnostic": {
            c.name: _diagnose(c)
            for c in inputs
            if c.lang == "en" and c.group in ("normal", "diagnostic")
        },
        "pairs": [asdict(p) for p in pairs],
    }
    destination.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
