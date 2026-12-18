"""在隔离快照中跟踪已见 C 批的逐点退步，只记录数量，不参与判分。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import Any
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "internal/development/2026-12-14-memory/repair-1216c"
BASE = ROOT / "benchmarks/results/repair-1216c"
Json = dict[str, Any]
PROFILES = {"core_02": (1, 0, 0), "core_03": (0, 1, 0), "full": (1, 1, 1)}
HEADER = re.compile(r"^(?:\[[^\[\]]*\]\s*)*")


def sha(p: Path) -> str:
    """对原始文件计算摘要。"""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def observe(stack: ExitStack, module: ModuleType, name: str, stats: Json) -> None:
    """在单进程私有临时库中包裹现有调用，原值原样返回。"""
    original = getattr(module, name)

    def track(*args: Any, **kwargs: Any) -> Any:
        out = original(*args, **kwargs)
        if name == "_candidates":
            stats["candidate_count"] = len(out.ranks)
        elif name == "apply_focus":
            stats["focus_count"] = None if args[0].focus is None else len(args[0].focus)
            stats["after_focus"] = len(args[1].ranks)
            stats["excluded"] = len(args[0].excluded)
        elif name == "relevant":
            stats["tested"] += 1
            stats["rejected"] += int(not out)
        elif name == "pack_sets":
            stats["before_pack"] = len(args[0])
            stats["packed"] = len(out.hits)
        elif name == "relevant_rows":
            stats["before_pack"] = len(args[0])
            stats["after_filter"] = len(out)
        elif name == "_choose_lengths":
            prior = {cid: row["text"] for cid, _, row in args[0]}
            stats["shortened"] = sum(len(row["text"]) < len(prior[cid]) for cid, _, row in out)
        elif name == "build_hits":
            stats["before_merge"] = len(out)
        return out

    stack.enter_context(patch.object(module, name, track))


def trace(case: Json, point: Json, profile: str) -> Json:
    """重建单侧原始写入步骤，只观察已登记的一个查询。"""
    from fastapi.testclient import TestClient

    from dmsa.mcp_server.http.app import create_app
    from dmsa.memory import CodingMemory, SearchPolicy
    from dmsa.memory.coding import evidence_pack, retrieval, search_flow
    from dmsa.memory.kernel import support_sets

    side = case[point["side"]]
    (record,) = [p for p in side["searches"] if p["probe_id"] == point["probe_id"]]
    r, e, s = PROFILES[profile]
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=r, evidence_sets=e, source_span=s
    )
    stats: Json = {"family": case["family"], "tested": 0, "rejected": 0, "shortened": 0}
    with (
        TemporaryDirectory() as tmp,
        closing(CodingMemory(Path(tmp) / "db", policy=policy)) as mem,
        TestClient(create_app(mem, "k"), headers={"X-Api-Key": "k"}) as http,
    ):
        for add in side["adds"]:
            assert http.post("/add", json=add).is_success
        with ExitStack() as stack:
            for module, names in [
                (search_flow, ("_candidates", "apply_focus")),
                (evidence_pack, ("pack_sets", "relevant_rows")),
                (support_sets, ("relevant", "_choose_lengths")),
                (retrieval, ("build_hits",)),
            ]:
                for name in names:
                    observe(stack, module, name, stats)
            response = http.post("/search", json=record["request"])
            assert response.is_success
            hits = response.json()["data"]
            stats["delivered"] = len(hits)
            stats["body_lengths"] = [len(HEADER.sub("", h["content"]).strip()) for h in hits]
    return stats


def replay(snapshot: Path) -> Json:
    """核对版本、输入和失分点，输出三个实验配置各自的阶段计数。"""
    import dmsa.memory

    assert Path(dmsa.memory.__file__).resolve().is_relative_to(snapshot)
    cases = OLD / "fresh/cases.jsonl"
    approval = json.loads((OLD / "acceptance/approval.json").read_bytes())
    assert sha(cases) == approval["inputs"][0]
    inputs = {c["case_id"]: c for c in map(json.loads, cases.read_bytes().splitlines())}
    info = OLD / "acceptance/empty.json"
    assert sha(info) == "2bbeb74d285db900ada3787a00dbc8b0f29d908632303a706c4aba21808faa1e"
    groups = json.loads(info.read_bytes())["comparisons"]
    report: Json = {"official_score": None, "snapshot": sha(snapshot / "snapshot.json"), "arms": {}}
    for arm in PROFILES:
        result = {}
        for point in groups["new_" + arm]["regressions"]:
            key = "/".join(point[n] for n in ("case_id", "side", "probe_id"))
            result[key] = trace(inputs[point["case_id"]], point, arm)
        report["arms"][arm] = result
    return report


def main() -> None:
    """父进程只负责选择本地已登记的产品快照，子进程不引入工作树中的产品。"""
    if not __debug__:
        sys.exit("复核需要启用断言")
    parser = argparse.ArgumentParser()
    parser.add_argument("version", choices=["c", "d"])
    parser.add_argument("--child", type=Path)
    args = parser.parse_args()
    if args.child:
        sys.stdout.write(json.dumps(replay(args.child), indent=2) + "\n")
        return
    folder = BASE.with_name("repair-1216" + args.version)
    meta = json.loads((folder / "manifest.json").read_bytes())
    product = folder / "product.zip"
    assert sha(product) == meta["archives"]["product.zip"]
    with TemporaryDirectory() as tmp, ZipFile(product) as archive:
        root = Path(tmp).resolve()
        raw = archive.read("snapshot.json")
        assert hashlib.sha256(raw).hexdigest() == meta["snapshot"]
        for name, value in {"snapshot.json": meta["snapshot"], **json.loads(raw)}.items():
            dest = (root / name).resolve()
            assert dest.is_relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(archive.read(name))
            assert sha(dest) == value
        env = {
            **os.environ,
            "PYTHONPATH": str(root / "src"),
            "PYTHONHASHSEED": "0",
            "DMSA_RSI_MODELS": "false",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        }
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(Path(__file__).resolve()),
                args.version,
                "--child",
                str(root),
            ],
            cwd=root,
            env=env,
            check=True,
        )


if __name__ == "__main__":
    main()
