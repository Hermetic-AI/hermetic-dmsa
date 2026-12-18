"""独立验收的本地封存检查，交接种子只检查目录和时间戳。"""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from benchmarks.memory_api.arms import POLICY_SWITCHES, resolve_arm
from benchmarks.memory_api.errors import MemoryApiEvalError

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
TEMP = Path(tempfile.gettempdir())
VER = TEMP / "dmsa-m4-review-r4ls0uyp" / "verified"
SEED = TEMP / "dmsa05" / "holdout-20261215"
ORIGINAL_ATIME_NS = {
    "cases.jsonl": 1797309176113643000,
    "gold.jsonl": 1797309176120900500,
    "manifest.json": 1797309176200604800,
}
DELIVERY = ROOT / "benchmarks/memory_api/eval06_delivery"
LOAN = DELIVERY / "v2"
BITS = {
    "baseline": "00000",
    "only_01": "10000",
    "only_05": "01000",
    "core_01_05": "11000",
    "core_02": "11100",
    "core_03": "11010",
    "core_04": "11001",
    "full": "11111",
}
NAMES = ("scope_revision", "support_state", "recheck", "evidence_sets", "source_span")
SNAPSHOT = "d6d893409540887f7477f991df5a44d5634e19291104aad497c28a9c8c3164e9"
FREEZE = "b47effdc0fc95263754c56ca1d59fd15f86c36363874c4b572d791e0d07002fa"
POLICY = {name: dict(zip(NAMES, map(int, bits), strict=True)) for name, bits in BITS.items()}
Json = dict[str, Any]


def require(ok: bool, why: str) -> None:
    """遇到结构异常中止验收，避免静默改分。"""
    if not ok:
        raise MemoryApiEvalError(why)


def stamp() -> str:
    """返回带时区的本机时间。"""
    return datetime.now(timezone.utc).astimezone().isoformat()


def sha(path: Path) -> str:
    """返回文件原始字节的摘要。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name: str, data: Json) -> None:
    """以独占创建方式登记，拒绝覆盖任何记录。"""
    with (HERE / name).open("x", encoding="utf8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def metadata() -> Json:
    """在打开题目前记录交接文件的原始系统时间，借阅仅保留写入时间。"""
    paths = sorted(SEED.iterdir())
    require([f.name for f in paths] == ["cases.jsonl", "gold.jsonl", "manifest.json"], "目录有变")
    stats: Json = {}
    for path in [*paths, LOAN / "loan_cases.jsonl", LOAN / "loan_gold.jsonl"]:
        state = path.stat()
        stats[path.name] = {"bytes": state.st_size, "mtime_ns": state.st_mtime_ns}
        if path.parent == SEED:
            stats[path.name].update(atime_ns=state.st_atime_ns, ctime_ns=state.st_ctime_ns)
            require(state.st_atime_ns == ORIGINAL_ATIME_NS[path.name], "有新的读取记录，停止")
    return stats


def history() -> Json:
    """仅审计历史回放清单及摘要，拒绝命中交接种子、借阅或未知整卷。"""
    locations: Counter[str] = Counter()
    lengths: Counter[int] = Counter()
    proofs: list[str] = []
    smoke = TEMP / "dmsa05/holdout-smoke-7/cases.jsonl"
    known = hashlib.sha256(smoke.read_text(encoding="utf8").encode()).hexdigest()
    frozen = json.loads((DELIVERY / "freeze.json").read_bytes())["sha256"]
    forbidden = {v for k, v in frozen.items() if "/v2/loan_" in k}

    def check(location: str, data: bytes) -> None:
        report = json.loads(data)
        entry = report["baseline_freeze"]["inputs"]
        size = int(entry["cases_lines"])
        require(size in {2, 8, 21, 22, 24, 25, 32}, "未知整卷")
        require(size != 32 or entry["cases_digest"] == known, "存在其他 32 题回放")
        require(
            not any(k in data for k in (b"holdout-20261215", b"loan_cases", b"loan_gold")),
            "输入重合",
        )
        require(not {entry["cases_digest"], entry["gold_digest"]} & forbidden, "输入摘要重合")
        for item in report["cases"]:
            cid = item["case_id"]
            require("20261215" not in cid and "loan" not in cid.lower(), "历史题号重合")
        lengths[size] += 1
        locations[location] += 1
        proofs.append(hashlib.sha256(data).hexdigest())

    for mask in ("dmsa*", "m4*", "eval06*"):
        for base in sorted(TEMP.glob(mask)):
            if base.is_dir():
                for f in sorted(base.rglob("results.json")):
                    require(SEED not in f.parents, "封存目录发现结果")
                    check(base.name, f.read_bytes())
    for path in (DELIVERY / "accepted/matrix.zip", DELIVERY / "v1.zip"):
        with ZipFile(path) as archive:
            for item in sorted(archive.namelist()):
                if item.endswith("/results.json"):
                    check(path.name, archive.read(item))
    return {
        "entries": len(proofs),
        "by_location": locations,
        "by_count": lengths,
        "sorted_result_sha256_join_lf": hashlib.sha256(
            "\n".join(sorted(proofs)).encode()
        ).hexdigest(),
        "smoke7_normalized_sha256": known,
        "candidate_matches": 0,
    }


def freeze() -> Json:
    """对照 M4 和 06 冻结清单，逐字节验算工作树及副本。"""
    ref = json.loads((HERE.parents[1] / "m4-comparison.json").read_bytes())
    manifest, contract = VER / "snapshot.json", DELIVERY / "freeze.json"
    require(sha(manifest) == SNAPSHOT == ref["snapshot_sha256"][-1], "M4 版本不符")
    require(sha(contract) == FREEZE == ref["frozen_manifest_sha256"], "06 版本不符")
    inc = json.loads(manifest.read_bytes())
    frozen = json.loads(contract.read_bytes())["sha256"]
    require(len(inc) == 372 and len(frozen) == 58 and len(ref["tests_sha256"]) == 5, "冻结数量有变")
    for name, tag in inc.items():
        require(sha(VER / name) == tag == sha(ROOT / name), "工作树与快照不符")
    for name, tag in {**frozen, **ref["tests_sha256"]}.items():
        require(sha(ROOT / name) == tag, "评分或测试文件有变")
    sources = [x for x in sorted(inc) if x.startswith("src/")]
    key = hashlib.sha256("".join(f"{inc[x]}  {x}\n" for x in sources).encode()).hexdigest()
    require(len(sources) == 327 and key == ref["product_python_sha256"][-1], "代码有变")
    for base in (ROOT, VER):
        index = {f.relative_to(base).as_posix() for f in (base / "src/dmsa").rglob("*.py")}
        require(index == set(sources), "存在额外源码")
    require(POLICY_SWITCHES == NAMES, "配置名称有变")
    for arm, policy in POLICY.items():
        spec = resolve_arm(arm)
        require(
            spec.available
            and spec.env()
            == {f"DMSA_FEATURE_{name.upper()}": str(n) for name, n in policy.items()},
            "配置有变",
        )
    return {
        "snapshot_sha256": SNAPSHOT,
        "snapshot_match": 372,
        "product_sha256": key,
        "product_match": 327,
        "eval06_sha256": FREEZE,
        "eval06_match": 58,
        "tests_match": 5,
        "arm_policy": POLICY,
    }


if __name__ == "__main__":
    attrs = metadata()
    previous = history()
    save(
        "history.json",
        {
            "at": stamp(),
            "official_score": None,
            "files": attrs,
            "history": previous,
            "freeze": freeze(),
        },
    )
