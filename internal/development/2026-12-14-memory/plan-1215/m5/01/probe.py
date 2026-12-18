"""在单独解释器内核实源码位置并执行一次版本切换。"""

import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import Any

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.temporal import AsOf

ARMS = dict(
    zip(
        ("baseline", "only_01", "only_05", "core_01_05", "core_02", "core_03", "core_04", "full"),
        ("00000", "10000", "01000", "11000", "11100", "11010", "11001", "11111"),
        strict=True,
    )
)
KEYS = ("scope_revision", "support_state", "recheck", "evidence_sets", "source_span")
Q = "Where does Nira live?"
DAY = "2026-04-15"
TEXT = "背景。" * 64 + "北京四月。\n住宿上限为650元。" + "说明。" * 62 + "\n培训除外。"
ASK = "北京四月住宿上限650元"
STAMP = 1773316800


def origins() -> dict[str, str]:
    """逐个核实本进程实际加载的产品模块，防止可编辑安装串版。"""
    src = Path(os.environ["PYTHONPATH"]).resolve()
    paths = {
        name: str(Path(mod.__file__).resolve())
        for name, mod in sys.modules.items()
        if (name == "dmsa" or name.startswith("dmsa.")) and mod and mod.__file__
    }
    assert paths
    assert all(Path(p).is_relative_to(src) for p in paths.values())
    return {
        key: paths["dmsa.memory.coding." + key]
        for key in ("engine", "schema", "storage_write", "search_flow")
    }


def run(path: Path, stage: str, bits: str) -> dict[str, Any]:
    """检查一个策略的独立数据库，完整保留每个断言的期望和实测值。"""
    switches = dict(zip(KEYS, map(int, bits), strict=True))
    policy = SearchPolicy(
        **switches, chunk_size=200, chunk_overlap=0, neighbor_window=0, dense_weight=0
    )
    checks: list[dict[str, Any]] = []
    result: dict[str, Any] = {"checks": checks, "policy": asdict(policy)}
    start = perf_counter()
    m = CodingMemory(path, policy=policy)
    result["open_ms"] = round((perf_counter() - start) * 1000, 3)
    db = m.store.db
    assert m.policy == policy
    assert all(getattr(m.policy, k) == v for k, v in switches.items())

    def check(key: str, actual: object, want: object, kind: str = "storage") -> None:
        checks.append(
            {"key": key, "actual": actual, "expected": want, "ok": actual == want, "kind": kind}
        )

    def add(user: str, rid: str, text: str) -> int:
        return m.add(rid, user, "s", [SourceMessage("user", text, STAMP)])

    def search(user: str, rev: int | None = None, q: str = Q, limit: int = 5) -> list[str]:
        hits = (
            m.search(q, user, limit, valid_at=DAY)
            if rev is None
            else m.temporal.search(q, user, limit, as_of=AsOf(revision=rev), valid_at=DAY).hits
        )
        return [h.content.split("]", 1)[-1].strip() for h in hits]

    def city(key: str, user: str, want: str, rev: int | None = None, kind: str = "read") -> None:
        rows = search(user, rev)
        check(key, rows, [f"Nira lives in {want}."] if want else [], kind)

    def epoch(user: str) -> int:
        return int(
            db.execute("SELECT epoch FROM scope_epochs WHERE user_id=?", (user,)).fetchone()[0]
        )

    def count(table: str, user: str) -> int:
        return int(
            db.execute(f"SELECT count(*) FROM {table} WHERE user_id=?", (user,)).fetchone()[0]
        )

    def cleared(user: str) -> None:
        for table in (
            "requests",
            "messages",
            "chunks",
            "temporal_facts",
            "scope_claims",
            "memory_stats",
            "source_bindings",
        ):
            check("clear." + user + "." + table, count(table, user), 0, "clear")
        city("empty." + user, user, "", kind="clear")
        city("history_empty." + user, user, "", 1, "clear")
        if user == "gone":
            city("history_new_empty", user, "", 2, "clear")

    try:
        exists = bool(
            db.execute("SELECT 1 FROM sqlite_master WHERE name='source_bindings'").fetchone()
        )
        check("schema", exists, stage != "seed")
        if stage == "seed":
            for user, place in (("a", "Oslo"), ("b", "Lima"), ("gone", "Kyoto")):
                check("seed." + user, add(user, "r", f"Nira lives in {place}."), 1)
                city("initial." + user, user, place)
            check("long", add("long", "r", TEXT), 1)
            result["old_long"] = search("long", q=ASK, limit=1)
            check("native_write", add("native", "r", "Nira lives in Oslo."), 1)
            check("native_change", add("native", "new", "Nira lives in Rome."), 2)
            result["native_current"] = search("native")
        if stage == "upgrade":
            check(
                "no_backfill", db.execute("SELECT count(*) FROM source_bindings").fetchone()[0], 0
            )
            city("old_before_update", "a", "Oslo")
            check("old_retry", add("long", "r", TEXT), 1)
            check("old_unbound", count("source_bindings", "long"), 0)
            old = search("long", q=ASK, limit=1)
            result["legacy_long"] = old
            if "1" in bits[2:]:
                check("no_unbound_join", old, [], "binding")
            else:
                check("legacy_recall", bool(old), True, "binding")
            check("update", add("a", "new", "Nira lives in Rome."), 2)
            check("grant", add("deny", "r", "Nira lives in Bern."), 1)
            city("before_denial", "deny", "Bern")
            with db:
                changed = db.execute("UPDATE memory_stats SET evicted=1 WHERE user_id='deny'")
                check("evicted_rows", changed.rowcount, 1)
            check("new_write", add("gone", "new", "Nira lives in York."), 2)
            city("before_clear", "gone", "York")
            check("before_clear_binding", count("source_bindings", "gone"), 1)
            m.delete_scope("gone")
            check("native_new", add("fresh", "r", "Nira lives in Oslo."), 1)
            check("native_new_change", add("fresh", "new", "Nira lives in Rome."), 2)
            result["new_native_current"] = search("fresh")
            check("branch_write", add("fork", "r", "Nira lives in Nice."), 1)
            check("bound_long", add("bound", "r", TEXT), 1)
        if stage in ("post_main", "post_branch"):
            user = "gone" if stage == "post_main" else "fork"
            check("final_epoch", epoch(user), 4 if user == "gone" else 3)
            city("final_recreated", user, "Delft", kind="reuse")
            city("final_before_clear", user, "", 1, "clear")
            check("no_orphan_binding", count("source_bindings", user), 1, "clear")
            if stage == "post_branch":
                result["before_cleanup_orphans"] = db.execute(
                    "SELECT COUNT(*) FROM source_bindings b LEFT JOIN messages m "
                    "ON m.user_id=b.user_id AND m.id=b.message_id WHERE m.id IS NULL"
                ).fetchone()[0]
                m.delete_scope(user)
                cleared(user)
                check("cleanup_epoch", epoch(user), 4)
                check("reuse_after_cleanup", add(user, "r", "Nira lives in Turin."), 5, "reuse")
                city("after_cleanup", user, "Turin", kind="reuse")
                city("before_cleanup", user, "", 3, "clear")
        if stage not in ("seed", "post_main", "post_branch"):
            check("old_unbound_after", count("source_bindings", "long"), 0)
            check("new_bound", count("source_bindings", "a"), 1)
            check(
                "revoked_persisted",
                db.execute("SELECT evicted FROM memory_stats WHERE user_id='deny'").fetchone()[0],
                1,
            )
            city("denied", "deny", "", kind="permission")
            city("denied_history", "deny", "", 1, "permission")
            city("current", "a", "Rome")
            city("old_history", "a", "Oslo", 1, "history")
            city("new_history", "a", "Rome", 2, "history")
            check("a_epoch", epoch("a"), 2)
            check("gone_epoch", epoch("gone"), 3)
            cleared("gone")
            bound = search("bound", q=ASK, limit=1)
            result["bound_long"] = bound
            if bits in ("11111", "11001"):
                check(
                    "bound_join", len(bound) == 1 and bound[0].endswith(TEXT[192:]), True, "binding"
                )
            if stage == "old_clear":
                city("fork_visible", "fork", "Nice")
                check("legacy_add", add("late", "r", "Nira lives in Riga."), 1)
                city("legacy_visible", "late", "Riga")
                m.delete_scope("fork")
            if stage == "after_old_clear":
                check("late_unbound", count("source_bindings", "late"), 0)
                result["late_current"] = search("late")
            if stage in ("old_clear", "after_old_clear"):
                cleared("fork")
                check("fork_epoch", epoch("fork"), 2)
            else:
                city("fork_visible", "fork", "Nice")
            if stage in ("again", "after_old_clear"):
                target = "gone" if stage == "again" else "fork"
                text = "Nira lives in Delft."
                expected = 4 if target == "gone" else 3
                try:
                    revision = add(target, "r", text)
                except Exception as exc:
                    check(
                        "reuse", f"{type(exc).__name__}: {exc} / {exc.__cause__}", expected, "reuse"
                    )
                    for table in (
                        "requests",
                        "messages",
                        "chunks",
                        "scope_claims",
                        "temporal_facts",
                    ):
                        check("atomic." + table, count(table, target), 0, "reuse")
                    check("unchanged_epoch", epoch(target), expected - 1, "reuse")
                    check("fresh_id", add(target, "fresh", text), expected, "reuse")
                    city("fresh_visible", target, "Delft", kind="reuse")
                else:
                    check("reuse", revision, expected, "reuse")
                    check("retry", add(target, "r", text), expected, "reuse")
                    city("recreated", target, "Delft", kind="reuse")
                    city("pre_clear_history", target, "", 1, "reuse")
                    check("new_epoch", epoch(target), expected, "reuse")
        check(
            "other_user_intact",
            db.execute("SELECT content FROM messages WHERE user_id='b'").fetchone()[0],
            "Nira lives in Lima.",
            "isolation",
        )
        city("other_user", "b", "Lima", kind="isolation")
        check(
            "no_foreign_hits",
            all(x == "Nira lives in Lima." for x in search("b")),
            True,
            "isolation",
        )
        if exists:
            orphans = db.execute(
                "SELECT b.user_id,b.revision FROM source_bindings b LEFT JOIN messages m "
                "ON m.user_id=b.user_id AND m.id=b.message_id WHERE m.id IS NULL"
            ).fetchall()
            result["orphan_bindings"] = [list(r) for r in orphans]
            check("orphan_count", len(orphans), 0, "clear")
        check("b_epoch", epoch("b"), 1)
        check("integrity", db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        check("foreign_keys", len(db.execute("PRAGMA foreign_key_check").fetchall()), 0)
        return result
    finally:
        m.close()


def main() -> None:
    """仅接受父进程创建的空白临时工作区。"""
    root = Path.cwd()
    assert root.name.startswith("m5-01-")
    assert (root / ".sandbox").is_file()
    stage = sys.argv[1]
    assert stage in {
        "seed",
        "upgrade",
        "restart",
        "downgrade",
        "again",
        "old_clear",
        "after_old_clear",
        "post_main",
        "post_branch",
    }
    origins()
    rows = {}
    for name, bits in ARMS.items():
        prefix = "branch-" if stage in ("old_clear", "after_old_clear", "post_branch") else ""
        rows[name] = run(root / (prefix + name + ".db"), stage, bits)
    data = {
        "pid": os.getpid(),
        "python": sys.version,
        "src": os.environ["PYTHONPATH"],
        "loaded": origins(),
        "arms": rows,
        "stage": stage,
    }
    (root / (stage + ".json")).write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    main()
