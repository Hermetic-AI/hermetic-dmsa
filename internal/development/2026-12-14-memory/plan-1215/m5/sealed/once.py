"""八组固定配置的单批验收，首次使用登记写入后不可重放。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from audit import audit
from guard import (
    BITS,
    DELIVERY,
    HERE,
    LOAN,
    SEED,
    VER,
    Json,
    freeze,
    history,
    metadata,
    require,
    save,
    sha,
    stamp,
)

from benchmarks.memory_api import replay
from benchmarks.memory_api.spec import digest, load_cases, load_gold, match_gold, operation_plan
from dmsa import memory

SOURCE = VER / "benchmarks/memory_api/data"
ENV = {
    **os.environ,
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "DMSA_RSI_MODELS": "false",
    "PYTHONHASHSEED": "0",
    "PYTHONPATH": os.pathsep.join([str(VER), str(VER / "src")]),
}
FAMILIES = [
    "paraphrase",
    "field_change",
    "order_swap",
    "invalid_source",
    "rename",
    "isolation",
    "renewal",
    "synonym",
]


def run(group: str, cases_file: Path, gold_file: Path, base: Path, arm: str) -> Json:
    """按冻结清单逐组开新进程，每侧使用一次空库。"""
    target = base / arm
    args = [
        sys.executable,
        "-B",
        "-m",
        "benchmarks.memory_api.replay",
        "--arm",
        arm,
        "--repeat",
        "1",
        "--out-dir",
        str(target),
        "--suite",
        "confirmation",
        "--cases",
        str(cases_file),
        "--gold",
        str(gold_file),
    ]
    if arm != "baseline":
        args += ["--compare", str(base / "baseline/results.json")]
    started = stamp()
    require(not target.exists(), "重复输出")
    proc = subprocess.run(args, cwd=VER, env=ENV, capture_output=True, check=False)
    require(proc.returncode == 0, f"{group}/{arm} 执行故障，禁止重放")
    return {"started": started, "finished": stamp(), "exit": proc.returncode}


def batch(group: str, inputs: tuple[Path, Path], size: int) -> Json:
    """原卷只取一次，按文件摘要锁定本批输入。各组结束后仅离线复算。"""
    public = group == "public"
    with TemporaryDirectory(prefix="sealed-06-") as tmp:
        base = Path(tmp)
        a, b = base / "cases.jsonl", base / "gold.jsonl"
        for source, dest in zip(inputs, (a, b), strict=True):
            dest.write_bytes(source.read_bytes())
        cases, gold = load_cases(a), load_gold(b)
        match_gold(cases, gold)
        require(len(cases) == size, "分母不符")
        profile: Json = {
            "official_score": None,
            "group": group,
            "pairs": size,
            "cases_sha256": sha(a),
            "gold_sha256": sha(b),
            "operations_sha256": digest(operation_plan(cases)),
        }
        if group == "seed":
            data = (SEED / "manifest.json").read_bytes()
            contract = json.loads(data)
            require(
                contract["seed"] == 20261215
                and contract["count"] == size
                and contract["families"] == FAMILIES,
                "交接清单不符",
            )
            families = [c.case_id.split("-")[2] for c in cases]
            require(all(f in FAMILIES for f in families), "题族不符")
            profile["family"] = families
            profile["language"] = [c.case_id.split("-")[-3] for c in cases]
            profile["manifest_digest"] = digest(contract)
        else:
            profile["family"] = [group] * size
        if group == "loan":
            frozen = json.loads((DELIVERY / "freeze.json").read_bytes())["sha256"]
            require(
                all(
                    sha(dest) == frozen["benchmarks/memory_api/eval06_delivery/v2/" + src.name]
                    for src, dest in zip(inputs, (a, b), strict=True)
                ),
                "借阅冻结文件有变",
            )
        if not public:
            save(group + "-opened.json", {"opened": stamp(), **profile})
        proofs: Json = {}
        for arm in BITS:
            require(
                (sha(a), sha(b)) == (profile["cases_sha256"], profile["gold_sha256"]), "输入漂移"
            )
            execution = run(group, a, b, base, arm)
            proofs[arm] = {**execution, **audit(base / arm, arm, cases, gold, public)}
        require(len({r["run_id"] for r in proofs.values()}) == 8, "运行编号重复")
        require(len({r["plan_digest"] for r in proofs.values()}) == 1, "判定计划不一致")
        return {**profile, "arms": proofs, "finished": stamp()}


def main() -> None:
    """先运行公开旁例，再独占登记两个封存分层的一次使用。"""
    require(
        Path(replay.__file__).is_relative_to(VER) and Path(memory.__file__).is_relative_to(VER),
        "未导入隔离快照",
    )
    check = json.loads((HERE / "history.json").read_bytes())
    require(freeze() == check["freeze"], "冻结清单不符")
    scripts = {name: sha(HERE / name) for name in ("guard.py", "audit.py", "once.py")}
    if sys.argv[1:] == ["public"]:
        p = batch(
            "public",
            (SOURCE / "confirmation_extra_cases.jsonl", SOURCE / "confirmation_extra_gold.jsonl"),
            2,
        )
        save("preflight.json", {"code": scripts, "faults_rejected_per_arm": 3, **p})
        return
    require(sys.argv[1:] == ["claim-once"], "仅接受 public 或 claim-once")
    require(not (HERE / "claimed.json").exists(), "本批已登记，禁止重复使用")
    trial = json.loads((HERE / "preflight.json").read_bytes())
    require(trial["code"] == scripts and len(trial["arms"]) == 8, "须先预检")
    require(json.loads(json.dumps(history())) == check["history"], "历史记录已变")
    require(metadata() == check["files"], "交接文件时间有变")
    save(
        "claimed.json",
        {
            "at": stamp(),
            "actor": "M5 独立 06",
            "official_score": None,
            "code": scripts,
            "groups": ["seed=20261215", "loan"],
            "arms": list(BITS),
            "repeat": 1,
            "history_sha256": sha(HERE / "history.json"),
            "public_sha256": sha(HERE / "preflight.json"),
            "plan_sha256": sha(HERE.parent / "plan.md"),
            "decision": "交接记录与本地清单支持首次产品回放。自登记起均视为已见，失败不重开。",
            "notes": "种子按八题型，借阅单列。主比较核心加 02 对核心，次比较加 03 对核心。",
        },
    )
    seed = batch("seed", (SEED / "cases.jsonl", SEED / "gold.jsonl"), 32)
    save("seed.json", seed)
    loan = batch("loan", (LOAN / "loan_cases.jsonl", LOAN / "loan_gold.jsonl"), 1)
    save("loan.json", loan)
    require(freeze() == check["freeze"], "运行后冻结摘要有变")
    save(
        "closed.json",
        {
            "at": stamp(),
            "official_score": None,
            "version_check": True,
            "state": "两层均完成，已见，禁止重开",
            "files": {f.name: sha(f) for f in sorted(HERE.glob("*.json"))},
        },
    )


if __name__ == "__main__":
    main()
