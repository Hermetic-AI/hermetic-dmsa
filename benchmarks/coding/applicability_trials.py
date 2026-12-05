"""冻结父版本、历史及模型，只切换正式 Search 的适用性判断。"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Any

from benchmarks.coding.chain_http import _http
from benchmarks.coding.frozen_ablation import parents
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET, codec, digest, window
from benchmarks.coding.public_solver import MODEL, solve, version
from benchmarks.coding.sequence_retry_trials import MODEL_HASH
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

CASES = ("click-c53d373", "marshmallow-5761bea", "tenacity-0bdf1d9", "tenacity-815c34f")
GENERATION_LIMIT = 512
REQUEST = re.compile(r"(?m)^\[request=([^\s\]]+)[^\n]*\]\n")
LOG = get_logger(__name__)


def load(path: Path) -> Any:
    """读取已有的盲测样本和历史。"""
    return json.loads(path.read_text(encoding="utf-8"))


def visible_requests(text: str) -> set[str]:
    """统计实际送达模型的来源，诊断说明不算旧修法。"""
    matches = list(REQUEST.finditer(text))
    return {
        item.group(1)
        for index, item in enumerate(matches)
        if not text[item.end() : matches[index + 1].start() if index + 1 < len(matches) else None]
        .lstrip()
        .startswith("Insufficient evidence:")
    }


def run(lab: Path, output: Path, cache: Path, sources: list[Path]) -> None:
    """输出两臂独立测试、来源代理指标、token 与延迟。"""
    model = version()
    if model != MODEL_HASH:
        raise DMSAError("assessment requires the frozen Qwen3 4B solver fingerprint")
    tok = codec()
    work = []
    for name in CASES:
        case = load(lab / "verified" / (name + ".json"))
        good, bad = load(lab / "history" / (name + ".json"))
        for noise in ("relevant", "noisy"):
            turns = sorted(
                good + (bad if noise == "noisy" else []), key=lambda turn: -turn["order"]
            )
            item = {
                "case": case,
                "noise": noise,
                "history_hash": digest(turns),
                "relevant_request_ids": [turn["request_id"] for turn in good],
                "noise_request_ids": [turn["request_id"] for turn in bad if noise == "noisy"],
            }
            work.append((item, turns))
    plan = {
        "model_name": MODEL,
        "model_digest": model,
        "development": "synthetic applicability regressions, no held-out repo tuning",
        "arms": {"baseline": 0, "applicability": 1},
        "memory_token_budget": BUDGET,
        "output_token_budget": GENERATION_LIMIT,
        "items": [item for item, _ in work],
    }
    plan_hash = digest(plan)
    manifest = output.with_suffix(".plan.json")
    if manifest.exists() and load(manifest) != plan:
        raise DMSAError("frozen applicability plan changed")
    write(manifest, plan)
    results: list[dict[str, Any]] = []
    for item, turns in work:
        case = item["case"]
        repo = next(
            (
                tree / case["repo"]
                for tree in [lab / "sources", *sources]
                if (tree / case["repo"] / ".git").exists()
            ),
            None,
        )
        if repo is None:
            raise DMSAError(f"missing pinned source checkout for {case['repo']}")
        trial: dict[str, Any] = {
            "repo": case["repo"],
            "task": case["task"],
            "revision": case["revision"],
            "noise": item["noise"],
            "arms": {},
        }
        for arm, setting in plan["arms"].items():
            with tempfile.TemporaryDirectory() as tmp:
                raw, add_ms, search_ms = _http(
                    turns,
                    case,
                    0,
                    Path(tmp),
                    applicability=setting,
                )
            evidence = window(tok, raw)
            seen = visible_requests(evidence)
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(repo, case["revision"], root)
                old_nodes = parents(repo, case, root)
                started = perf_counter()
                result = solve(
                    root,
                    case["query"],
                    repo.name,
                    evidence,
                    model,
                    cache,
                    first_limit=GENERATION_LIMIT,
                    repair=False,
                )
                solve_ms = (perf_counter() - started) * 1000
                old_exit = (
                    independent_tests(repo, case["revision"], root, old_nodes)[0]
                    if old_nodes
                    else None
                )
                code, detail = judge(repo, case, root, result["edit_status"])
            if code not in (0, 1) or old_exit not in (None, 0, 1):
                raise DMSAError(f"unscorable {repo.name}/{case['task']} {arm}: {detail}")
            trial["arms"][arm] = {
                **result,
                "visible_hash": digest(evidence),
                "memory_tokens": len(tok.encode(evidence).ids),
                "visible_requests": sorted(seen),
                "noise_retrieved": len(seen.intersection(item["noise_request_ids"])),
                "relevant_not_retrieved": len(set(item["relevant_request_ids"]) - seen),
                "old_exit": old_exit,
                "test_exit": code,
                "pass": code == 0 and old_exit in (None, 0),
                "mean_add_ms": add_ms,
                "search_ms": search_ms,
                "solve_ms_including_cache": solve_ms,
            }
        baseline, candidate = (trial["arms"][arm] for arm in plan["arms"])
        trial["delta"] = int(candidate["pass"]) - int(baseline["pass"])
        results.append(trial)
        deltas = [row["delta"] for row in results]
        write(
            output,
            {
                "plan": plan_hash,
                "complete": len(results) == len(work),
                "rescued": deltas.count(1),
                "harmed": deltas.count(-1),
                "net": sum(deltas),
                "retrieval_note": (
                    "Source visibility is a proxy for retrieval errors, not proof of model use."
                ),
                "results": results,
            },
        )
        LOG.info("completed applicability pair", repo=trial["repo"], noise=trial["noise"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--sources", type=Path, action="append", default=[])
    args = parser.parse_args()
    run(args.lab.resolve(), args.output.resolve(), args.cache.resolve(), args.sources)
