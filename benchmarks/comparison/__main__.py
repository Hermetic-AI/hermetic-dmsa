"""固定子进程入口，参数只有存储目录和服务端生成的实验标识。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

from benchmarks.comparison.embedding import OLLAMA, digest
from benchmarks.comparison.evaluate import evaluate, probe
from benchmarks.comparison.grading import RULESET
from dmsa.console.comparison.experiments import checkpoint, finish
from dmsa.console.comparison.store import Json, Store, encode, event, one


async def execute(store: Store, exp: str, run: str, cfg: Json) -> None:
    """每次仅载入有限题数，各系统单独限流。"""
    with store.open(True) as db:
        snapshot = json.loads(one(db, "SELECT snapshot FROM runs WHERE id=?", run)[0])
        db.execute("UPDATE runs SET status='running' WHERE id=?", (run,))
        event(db, store, run, "log", "run started")
    failure = None
    implementation = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        if path.name not in {"scale.py", "holdout.py", "replay.py"}:
            implementation.update(path.read_bytes())
    signature = {"ruleset": RULESET, "worker_sha256": implementation.hexdigest()}
    if snapshot.get("implementation", signature) != signature:
        failure = "执行器或裁判已更改，请新建实验"
    else:
        snapshot["implementation"] = signature
        with store.open(True) as db:
            db.execute("UPDATE runs SET snapshot=? WHERE id=?", (encode(snapshot), run))
    if (
        os.environ.get("OPENAI_BASE_URL", "").rstrip("/") == OLLAMA + "/v1"
        and cfg.get("answer_model")
        and not cfg["answer_model"].startswith("@gateway:")
    ):
        try:
            version = await asyncio.to_thread(digest, cfg["answer_model"], 20)
            if snapshot.get("answer_digest", version) != version:
                failure = "回答模型版本改变，请新建实验"
            else:
                snapshot["answer_digest"] = version
                with store.open(True) as db:
                    db.execute("UPDATE runs SET snapshot=? WHERE id=?", (encode(snapshot), run))
        except Exception:
            failure = "本机回答模型不可用，无法确认版本"
    concurrency = snapshot["default_params"].get("concurrency", 1)
    gate = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()

    async def single(case: Json, attempt: int) -> None:
        async with gate:
            cid = case["case_id"]
            if failure:
                checkpoint(store, run, cid, {"status": "failed", "error_message": failure})
                return
            ns = f"{exp}__{snapshot['id']}__{cid}"
            try:
                result = await evaluate(snapshot, case, ns, cfg, retry=bool(attempt))
            except Exception:
                result = {"status": "failed", "error_message": "adapter failed"}
            async with lock:
                audit = result.get("audit", {})
                if audit.get("effective") and "models" in audit:
                    if "execution_models" not in snapshot:
                        snapshot["execution_models"] = audit["models"]
                        with store.open(True) as db:
                            db.execute(
                                "UPDATE runs SET snapshot=? WHERE id=?", (encode(snapshot), run)
                            )
                    elif snapshot["execution_models"] != audit["models"]:
                        result = {"status": "failed", "error_message": "模型版本与本次快照不一致"}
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
    if sys.argv[1] == "health":
        from benchmarks.comparison.health import inspect_all

        checks = await inspect_all(json.loads(sys.stdin.buffer.read()))
        sys.stdout.buffer.write(encode(checks).encode("utf-8"))
        return
    if sys.argv[1] == "probe":
        result = await probe(
            json.loads(sys.stdin.buffer.read()), Path(sys.argv[2]) if len(sys.argv) > 2 else None
        )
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
