"""固定子进程入口，参数只有存储目录和服务端生成的实验标识。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from benchmarks.comparison.evaluate import evaluate, probe
from dmsa.console.comparison.experiments import checkpoint, finish
from dmsa.console.comparison.store import Json, Store, encode, event, one


async def execute(store: Store, exp: str, run: str, cfg: Json) -> None:
    """每次仅载入有限题数，各系统单独限流。"""
    with store.open(True) as db:
        snapshot = json.loads(one(db, "SELECT snapshot FROM runs WHERE id=?", run)[0])
        db.execute("UPDATE runs SET status='running' WHERE id=?", (run,))
        event(db, store, run, "log", "run started")
    concurrency = snapshot["default_params"].get("concurrency", 1)
    gate = asyncio.Semaphore(concurrency)

    async def single(case: Json, attempt: int) -> None:
        async with gate:
            cid = case["case_id"]
            ns = f"{exp}__{snapshot['id']}__{cid}"
            try:
                result = await evaluate(snapshot, case, ns, cfg, retry=bool(attempt))
            except Exception:
                result = {"status": "failed", "error_message": "adapter failed"}
            checkpoint(store, run, cid, result)

    position = 0
    while True:
        with store.open() as db:
            batch = db.execute(
                """SELECT s.position,s.body,r.attempt FROM samples s JOIN results r
                     ON r.case_id=s.case_id AND r.run_id=? WHERE r.status='pending'
                     AND s.split_id=(SELECT split_id FROM experiments WHERE id=?)
                     AND s.position>=? ORDER BY s.position LIMIT ?""",
                (run, exp, position, concurrency * 2),
            ).fetchall()
        if not batch:
            break
        await asyncio.gather(*(single(json.loads(row[1]), row[2]) for row in batch))
        position = batch[-1][0] + 1


async def main() -> None:
    """所有入参均来自控制台，禁止动态导入。"""
    if sys.argv[1] == "probe":
        result = await probe(json.loads(sys.stdin.buffer.read()))
        sys.stdout.buffer.write(encode(result).encode("utf-8"))
        return
    store = Store(Path(sys.argv[1]))
    exp = sys.argv[2]
    with store.open(True) as db:
        cfg = json.loads(one(db, "SELECT evaluator FROM experiments WHERE id=?", exp)[0])
        db.execute("UPDATE experiments SET status='running' WHERE id=?", (exp,))
        runs = db.execute(
            "SELECT id FROM runs WHERE experiment_id=? AND status='queued'", (exp,)
        ).fetchall()
    await asyncio.gather(*(execute(store, exp, r[0], cfg) for r in runs))
    finish(store, exp)


if __name__ == "__main__":
    asyncio.run(main())
