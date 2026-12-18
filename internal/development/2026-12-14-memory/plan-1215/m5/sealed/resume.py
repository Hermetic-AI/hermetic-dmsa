"""恢复已有登记的首次产品回放，不覆盖登记、不重建题目、不重复任何已执行组。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from audit import audit
from guard import (
    BITS,
    HERE,
    LOAN,
    SEED,
    TEMP,
    VER,
    Json,
    freeze,
    history,
    require,
    save,
    sha,
    stamp,
)
from once import FAMILIES, batch, run

from benchmarks.memory_api import replay
from benchmarks.memory_api.spec import digest, load_cases, load_gold, match_gold, operation_plan
from dmsa import memory


def verify() -> Json:
    """不读取验收题，用公开种子 7 检查简称映射与中断现场。"""
    require(
        Path(replay.__file__).is_relative_to(VER) and Path(memory.__file__).is_relative_to(VER),
        "快照未生效",
    )
    claim = json.loads((HERE / "claimed.json").read_bytes())
    require(claim["at"] == "2026-12-16T09:23:43.325726+08:00", "登记不符")
    for key, value in claim["code"].items():
        require(sha(HERE / key) == value, "原执行脚本或检查脚本变化")
    for key, label in (("preflight.json", "public_sha256"), ("history.json", "history_sha256")):
        require(sha(HERE / key) == claim[label], "前置检查摘要变化")
    for marker in ("seed-opened", "loan-opened", "seed", "loan", "closed", "resumed"):
        require(not (HERE / (marker + ".json")).exists(), "已有批次输出，停止")
    previous = json.loads((HERE / "history.json").read_bytes())
    require(freeze() == previous["freeze"], "冻结清单不符")
    require(json.loads(json.dumps(history())) == previous["history"], "历史记录已变")
    files = {}
    for path in sorted(SEED.iterdir()):
        before = previous["files"][path.name]
        info = path.stat()
        require(
            info.st_size == before["bytes"]
            and info.st_mtime_ns == before["mtime_ns"]
            and info.st_ctime_ns == before["ctime_ns"],
            "原件发生变化",
        )
        files[path.name] = info.st_atime_ns
    require(set(files) == {"cases.jsonl", "gold.jsonl", "manifest.json"}, "原件不完整")
    seen = TEMP / "dmsa05/holdout-smoke-7"
    manifest = json.loads((seen / "manifest.json").read_bytes())
    require(manifest["families"] == FAMILIES, "公开题型有变")
    sample = load_cases(seen / "cases.jsonl")
    mapping = {c.case_id.split("-")[2]: FAMILIES[i % 8] for i, c in enumerate(sample)}
    require(len(sample) == 32 and len(mapping) == 8, "公开样例结构异常")
    require(
        all(mapping[c.case_id.split("-")[2]] == FAMILIES[i % 8] for i, c in enumerate(sample)),
        "公开样例映射不符",
    )
    return {
        "claimed_sha256": sha(HERE / "claimed.json"),
        "at": stamp(),
        "official_score": None,
        "checkpoint": "once.py:114 题族不符，原始摘要只在内存中，程序退出时临时副本已清理。",
        "product_calls_before_resume": 0,
        "lost_source_hash": True,
        "file_metadata_match": True,
        "atime_after_first_load_ns": files,
        "smoke_mapping": mapping,
        "smoke_checked": len(sample),
        "recovery": "沿用原登记、原文件、原组序及原评分。仅修复审计题型映射，未重建题目。",
        "script_sha256": sha(Path(__file__)),
    }


def seed_batch(mapping: dict[str, str]) -> Json:
    """锁定交接原件并落盘摘要，逐组调用登记时的执行和检查函数。"""
    with TemporaryDirectory(prefix="sealed-06-") as tmp:
        base = Path(tmp)
        a, b = base / "cases.jsonl", base / "gold.jsonl"
        for dest in (a, b):
            dest.write_bytes((SEED / dest.name).read_bytes())
        source = (SEED / "manifest.json").read_bytes()
        opened: Json = {
            "official_score": None,
            "opened": stamp(),
            "group": "seed",
            "cases_sha256": sha(a),
            "gold_sha256": sha(b),
            "manifest_sha256": hashlib.sha256(source).hexdigest(),
        }
        save("seed-opened.json", opened)
        manifest = json.loads(source)
        cases, gold = load_cases(a), load_gold(b)
        match_gold(cases, gold)
        require(
            len(cases) == manifest["count"] == 32 and manifest["seed"] == 20261215,
            "原卷不符合交接记录",
        )
        require(manifest["families"] == FAMILIES, "交接题型不符")
        kind = [mapping.get(c.case_id.split("-")[2], "unknown") for c in cases]
        expected = [FAMILIES[i % 8] for i in range(len(cases))]
        profile = {
            **opened,
            "pairs": len(cases),
            "family": expected,
            "family_tags_matched": sum(x == y for x, y in zip(kind, expected, strict=True)),
            "language": [c.case_id.split("-")[-3] for c in cases],
            "operations_sha256": digest(operation_plan(cases)),
        }
        save("seed-plan.json", profile)
        proofs: Json = {}
        for arm in BITS:
            require(
                sha(a) == opened["cases_sha256"] and sha(b) == opened["gold_sha256"], "输入漂移"
            )
            execution = run("seed", a, b, base, arm)
            proofs[arm] = {**execution, **audit(base / arm, arm, cases, gold, False)}
        require(len({r["run_id"] for r in proofs.values()}) == 8, "运行编号重复")
        require(len({r["plan_digest"] for r in proofs.values()}) == 1, "判定计划不符")
        return {**profile, "arms": proofs, "finished": stamp()}


def main() -> None:
    """仅可恢复一次，所有已开标志和历史证据均独占保留。"""
    recovery = verify()
    save("resumed.json", recovery)
    seed = seed_batch(recovery["smoke_mapping"])
    save("seed.json", seed)
    loan = batch("loan", (LOAN / "loan_cases.jsonl", LOAN / "loan_gold.jsonl"), 1)
    save("loan.json", loan)
    require(freeze() == json.loads((HERE / "history.json").read_bytes())["freeze"], "版本变化")
    require(
        len({r["run_id"] for d in (seed, loan) for r in d["arms"].values()}) == 16,
        "存在重复运行编号",
    )
    save(
        "closed.json",
        {
            "at": stamp(),
            "official_score": None,
            "version_check": True,
            "state": "两层首次产品回放均已完成，全部已见，禁止重开",
            "files": {f.name: sha(f) for f in sorted(HERE.glob("*.json"))},
        },
    )


if __name__ == "__main__":
    main()
