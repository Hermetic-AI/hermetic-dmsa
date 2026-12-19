"""冻结实验、逐题检查点和失败恢复。"""

from __future__ import annotations

import hashlib
import json
import sqlite3

from dmsa.console.comparison.config import check_service, evaluator, obj, params, public, safe
from dmsa.console.comparison.datasets import required
from dmsa.console.comparison.health import configured, validate
from dmsa.console.comparison.profiles import SCORE, diagnostic
from dmsa.console.comparison.store import Json, Store, encode, event, one, progress, uid
from dmsa.errors import ConsoleError

ACTIVE = ("queued", "running")


def read_system(db: sqlite3.Connection, key: str) -> Json:
    """从注册表读取配置，仅供内部冻结和试跑。"""
    return obj(json.loads(one(db, "SELECT config FROM systems WHERE id=?", key)[0]))


def describe(db: sqlite3.Connection, exp: str) -> Json:
    """汇总实验与各运行当前的已提交进度。"""
    info = dict(
        one(
            db,
            """SELECT e.id,e.name,e.status,e.created_at,e.evaluator,
                     s.dataset_id,s.name AS split_name FROM experiments e
                     JOIN splits s ON e.split_id=s.id WHERE e.id=?""",
            exp,
        )
    )
    info["evaluator_config"] = json.loads(info.pop("evaluator"))
    info["runs"] = [
        {
            "id": r["id"],
            "system_id": r["system_id"],
            "status": r["status"],
            "system_snapshot": public(json.loads(r["snapshot"])),
            "progress": progress(db, r["id"]),
            "log_file_path": f"logs/{exp}/{r['id']}.jsonl",
        }
        for r in db.execute("SELECT * FROM runs WHERE experiment_id=? ORDER BY rowid", (exp,))
    ]
    return info


def create(store: Store, body: Json, models: bool) -> str:
    """一次事务生成所有冻结运行，给每道题预留检查点。"""
    exp = uid("exp")
    ids = body.get("system_ids")
    overrides = obj(body.get("overrides", body.get("system_overrides", {})))
    if not isinstance(ids, list) or not 1 <= len(ids) <= 32:
        raise ConsoleError("expected 1 to 32 systems")
    cfg = evaluator(body.get("evaluator_config", {}), models)
    from dmsa.model_gateway import freeze

    cfg = dict(cfg)
    for key, feature in (("answer_model", "eval.answer"), ("judge_model", "eval.judge")):
        if cfg.get(key) == "@gateway":
            cfg[key] = freeze(feature)
        elif str(cfg.get(key, "")).startswith("@gateway:"):
            raise ConsoleError("新建实验请使用 @gateway")
    safe(body.get("name"))
    with store.open(True) as db:
        sid = one(
            db,
            "SELECT id FROM splits WHERE dataset_id=? AND name=?",
            required(body.get("dataset_id")),
            required(body.get("split_name")),
        )[0]
        db.execute(
            "INSERT INTO experiments(id,name,split_id,evaluator,status) VALUES(?,?,?,?,'queued')",
            (exp, required(body.get("name", exp)), sid, encode(cfg)),
        )
        digest = hashlib.sha256()
        verified = True
        labeled = 0
        for (raw,) in db.execute(
            "SELECT body FROM samples WHERE split_id=? ORDER BY position", (sid,)
        ):
            digest.update(raw.encode() + b"\n")
            label = json.loads(raw).get("rubric")
            verified = verified and bool(label and label.get("reviewed"))
            labeled += int(label is not None)
        count, seed = one(db, "SELECT count,seed FROM splits WHERE id=?", sid)
        if labeled not in (0, count):
            raise ConsoleError("同一切片不能混用已标注和未标注的证据")
        selected = set()
        for item in ids:
            spec = item if isinstance(item, dict) else {"id": item}
            key = required(spec.get("id", spec.get("system_id")))
            if key in selected:
                raise ConsoleError("duplicate system")
            selected.add(key)
            snap = read_system(db, key)
            check_service(snap, models)
            if diagnostic(snap) and (not verified or not cfg.get("answer_model")):
                raise ConsoleError("上界组需要逐题人工确认的证据与回答模型")
            if "check_ids" in body:
                limits = obj(overrides.get(key, {})) | obj(
                    spec.get("params", spec.get("overrides", {}))
                )
                validate(db, configured(snap, limits.get("top_k")), obj(body["check_ids"]).get(key))
            snap["evaluation"] = {
                "score_version": SCORE,
                "sha256": digest.hexdigest(),
                "seed": seed,
                "labeled": labeled,
                "reviewed": verified if labeled else None,
                "split_id": sid,
            }
            if "retrieval" in snap["connection"]:
                snap["family_id"] = "dmsa"
            snap["default_params"] = params(
                {
                    **snap["default_params"],
                    **obj(overrides.get(key, {})),
                    **obj(spec.get("params", spec.get("overrides", {}))),
                }
            )
            run = uid("run")
            db.execute(
                """INSERT INTO runs(id,experiment_id,system_id,snapshot,status)
                       VALUES(?,?,?,?,'queued')""",
                (run, exp, key, encode(snap)),
            )
            db.execute(
                """INSERT INTO results(run_id,case_id,status)
                       SELECT ?,case_id,'pending' FROM samples WHERE split_id=?""",
                (run, sid),
            )
        if set(overrides) - selected:
            raise ConsoleError("override for unselected system")
    return exp


def retry(store: Store, exp: str, models: bool) -> None:
    """成功结果保持原样，失败题重新排队，不读取现行系统注册。"""
    with store.open(True) as db:
        row = one(db, "SELECT status,evaluator FROM experiments WHERE id=?", exp)
        evaluator(json.loads(row[1]), models)
        for snapshot in db.execute("SELECT snapshot FROM runs WHERE experiment_id=?", (exp,)):
            frozen = json.loads(snapshot[0])
            check_service(frozen, models)
            if frozen.get("evaluation", {}).get("score_version", SCORE) != SCORE:
                raise ConsoleError("评分版本已改变，请新建评测")
        if row[0] != "partial_failed":
            raise ConsoleError("no failed cases to retry")
        db.execute("UPDATE experiments SET status='queued' WHERE id=?", (exp,))
        db.execute(
            """UPDATE runs SET status='queued',failed=0
               WHERE experiment_id=? AND status='partial_failed'""",
            (exp,),
        )
        db.execute(
            """UPDATE results SET status='pending',detail=NULL,f1=NULL,judge=NULL,
                latency=NULL,tokens=NULL WHERE status='failed'
                AND run_id IN (SELECT id FROM runs WHERE experiment_id=?)""",
            (exp,),
        )


def checkpoint(store: Store, run: str, cid: str, result: Json) -> None:
    """单题提交后即可查询，日志只允许结构化状态。"""
    scores = result.get("scores", {}) if result["status"] == "success" else {}
    with store.open(True) as db:
        changed = db.execute(
            """UPDATE results SET status=?,attempt=attempt+1,f1=?,judge=?,latency=?,
                   tokens=?,detail=? WHERE run_id=? AND case_id=? AND status='pending'""",
            (
                result["status"],
                scores.get("f1"),
                scores.get("judge"),
                result.get("timing_ms", {}).get("search"),
                result.get("token_usage", {}).get("total"),
                encode(result),
                run,
                cid,
            ),
        )
        if not changed.rowcount:
            return
        ok = result["status"] == "success"
        db.execute(
            "UPDATE runs SET completed=completed+?,failed=failed+? WHERE id=?", (ok, not ok, run)
        )
        event(
            db,
            store,
            run,
            "progress",
            result.get("error_message") or "case completed",
            case_id=cid,
            case_status=result["status"],
        )


def finish(store: Store, exp: str, interrupted: bool = False) -> None:
    """子进程退出或重启后，只有未提交部分标记为可重试。"""
    with store.open(True) as db:
        if one(db, "SELECT status FROM experiments WHERE id=?", exp)[0] not in ACTIVE:
            return
        overall = "completed"
        for run, old in db.execute(
            "SELECT id,status FROM runs WHERE experiment_id=?", (exp,)
        ).fetchall():
            if old == "completed":
                continue
            pending = db.execute(
                """UPDATE results SET status='failed',attempt=attempt+1,detail=?
                       WHERE run_id=? AND status='pending'""",
                (encode({"error_message": "worker interrupted"}), run),
            )
            db.execute("UPDATE runs SET failed=failed+? WHERE id=?", (pending.rowcount, run))
            status = "partial_failed" if progress(db, run)["failed"] else "completed"
            if status != "completed":
                overall = status
            db.execute("UPDATE runs SET status=? WHERE id=?", (status, run))
            event(db, store, run, "done", "worker interrupted" if interrupted else "run finished")
        db.execute("UPDATE experiments SET status=? WHERE id=?", (overall, exp))
