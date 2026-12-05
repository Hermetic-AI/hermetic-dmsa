"""在新仓库用同一模型、来源和预算验收历史证据链及一次补丁纠错。"""

from __future__ import annotations

import argparse
import ast
import json
import re
import tempfile
from pathlib import Path

from benchmarks.coding.chain_cases import CONFIRMATION, PILOT, frozen_history
from benchmarks.coding.chain_http import _http as _http
from benchmarks.coding.chain_outcomes import summarize
from benchmarks.coding.chain_read import targeted
from benchmarks.coding.public_cases import candidate, checkout, verify
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET, codec, digest
from benchmarks.coding.public_solver import MODEL, excerpts, package_files, solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError
from dmsa.gradient.release import evaluate
from dmsa.memory import SourceReader
from dmsa.observability.logging import get_logger

MODES = {"fixed": 0, "entry": 1, "pair": 2}


def _budget(tok, raw):
    ids = tok.encode(raw).ids
    text = raw if len(ids) <= BUDGET else tok.decode(ids[:BUDGET]).rstrip("\ufffd")
    return read_window(tok, text)


def _read(root, repo, query, evidence, mode, tok, *, exact=False):
    if not exact:
        reads, _ = targeted(root, repo, query, evidence, mode, tok)
        return tuple(reads)
    files = package_files(root, repo)
    seen = {
        p: set(map(int, re.findall(r"^(\d+)\|", v, re.M)))
        for p, v in excerpts(root, query, repo).items()
    }

    def tokens(s):
        return len(tok.encode(s).ids)

    points = dict(re.findall(r"^(entry|implementation)=([^\s]+) @[a-f0-9]{64}$", evidence, re.M))

    def at(key, budget):
        path, _, symbol = points.get(key, "").partition("::")
        if path not in files or not symbol:
            return None
        reader = SourceReader({path: files[path]})
        return reader.read(
            query,
            f"[path={path}][symbol={symbol}]",
            {},
            token_count=tokens,
            max_tokens=budget,
            target=(path, symbol),
        )

    if mode == 2 and "implementation" in points:
        first = at("entry", 126)
        second = at("implementation", 126)
        if (
            first
            and second
            and first.path != second.path
            and tokens(first.text + "\n" + second.text) <= BUDGET
        ):
            return first, second
    first = at("entry", BUDGET) if mode else None
    return first or SourceReader(files).read(query, evidence, seen, token_count=tokens), None


def _case(repo, kind, ref, lab, split):
    cache = lab / "verified" / f"{repo.name}-{ref}.json"
    if not cache.exists():
        case = candidate(repo, ref, kind)
        checked = verify(repo, case)
        if checked["status"] != "ready":
            raise DMSAError(f"upstream preflight failed for {repo.name}/{ref}: {checked}")
        write(cache, {**case, "split": split, "preflight": [checked["base"], checked["gold"]]})
    return json.loads(cache.read_text("utf8"))


def run(
    lab: Path, previous: Path, dest: Path, *, confirmation: bool = False, cache: Path | None = None
):
    """每次从干净父版本开始，冻结历史后判分，缺少判分即停止验收。"""
    model, tok = version(), codec()
    root_dir = Path(__file__).resolve().parents[2]
    program = digest(
        {
            p.relative_to(root_dir).as_posix(): ast.dump(ast.parse(p.read_text("utf8")))
            for folder in (root_dir / "src" / "dmsa", root_dir / "benchmarks" / "coding")
            for p in sorted(folder.rglob("*.py"))
        }
    )
    rows, receipts = [], []
    for project, kinds in (CONFIRMATION if confirmation else PILOT).items():
        split = "dev" if project == "click" else "holdout"
        repo = (previous if split == "dev" else lab) / "sources" / project
        for kind, refs in kinds.items():
            for ref in refs:
                case = _case(repo, kind, ref, lab, split)
                good, noise = frozen_history(lab, repo, case)
                for level in ("relevant", "noisy"):
                    turns = sorted(
                        good + (noise if level == "noisy" else []), key=lambda t: -t["order"]
                    )
                    group = {}
                    for arm, mode in MODES.items():
                        seal = digest([model, case, turns, arm, program, BUDGET, 512])
                        saved = (
                            lab
                            / "runs"
                            / model[:12]
                            / program[:12]
                            / project
                            / ref
                            / level
                            / (arm + ".json")
                        )
                        if saved.exists():
                            receipt = json.loads(saved.read_text("utf8"))
                            if receipt["seal"] != seal:
                                raise DMSAError("receipt fingerprint changed")
                        else:
                            with tempfile.TemporaryDirectory() as tmp:
                                root = Path(tmp) / "src-tree"
                                checkout(repo, case["revision"], root)
                                raw, add_ms, search_ms = _http(turns, case, mode, Path(tmp))
                                evidence = _budget(tok, raw)
                                one, two = _read(root, project, case["query"], evidence, mode, tok)
                                result = solve(
                                    root,
                                    case["query"],
                                    project,
                                    evidence,
                                    model,
                                    cache or lab / "cache",
                                    extra=one,
                                    second=two,
                                    read_window=lambda s: read_window(tok, s),
                                    repair=True,
                                )
                                code, detail = judge(repo, case, root, result["edit_status"])
                                if code not in (0, 1):
                                    raise DMSAError(
                                        f"invalid judge for {project}/{ref} {arm}: {detail}"
                                    )
                            receipt = {
                                **result,
                                "repo": project,
                                "task": case["task"],
                                "kind": kind,
                                "noise": level,
                                "split": split,
                                "arm": arm,
                                "seal": seal,
                                "test_exit": code,
                                "initial_exit": 1
                                if result["initial_status"] == "invalid_edit"
                                else code,
                                "add_ms": add_ms,
                                "search_ms": search_ms,
                                "two_reads": bool(two),
                                "read_points": [
                                    {
                                        "path": v.path,
                                        "symbol": v.symbol,
                                        "first": v.first,
                                        "last": v.first + len(v.lines) - 1,
                                    }
                                    for v in (one, two)
                                    if v
                                ],
                                "evidence_tokens": len(tok.encode(evidence).ids),
                                "source_tokens": BUDGET,
                                "chain": raw.split("[request=", 1)[0][:650],
                                "test_log": detail,
                            }
                            write(saved, receipt)
                        receipts.append(receipt)
                        group[arm] = receipt
                    a, b = group["fixed"], group["pair"]
                    rows.append(
                        {
                            "repo": project,
                            "split": split,
                            "task": case["task"],
                            "kind": kind,
                            "noise": level,
                            "revision": case["revision"],
                            "model": model,
                            "history_hash": digest(turns),
                            "test_hash": digest(case["nodes"]),
                            "seed": 42,
                            "policy": "pair",
                            "baseline_exit": a["test_exit"],
                            "candidate_exit": b["test_exit"],
                            "baseline_tokens": a["input_tokens"] + a["output_tokens"],
                            "candidate_tokens": b["input_tokens"] + b["output_tokens"],
                            "add_delta_ms": b["add_ms"] - a["add_ms"],
                            "search_delta_ms": b["search_ms"] - a["search_ms"],
                        }
                    )
                    get_logger(__name__).info(
                        "paired upstream tests completed", repo=project, task=ref, noise=level
                    )
    release = evaluate(
        {"policies": {"pair": {"diagnostic_weight": 0.0, "history_chain": 2}}, "rows": rows}
    )
    write(
        dest,
        {
            "model": model,
            "code_sha256": program,
            "model_name": MODEL,
            "cohort": "confirmation" if confirmation else "pilot",
            "history_budget": BUDGET,
            "source_budget": BUDGET,
            "output_limit": 512,
            "release": release,
            "slices": {
                split: summarize([r for r in receipts if r["split"] == split])
                for split in ("dev", "holdout")
            },
            "gate_rows": rows,
            "receipts": receipts,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lab", "previous", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--confirmation", action="store_true")
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    run(
        args.lab.resolve(),
        args.previous.resolve(),
        args.output.resolve(),
        confirmation=args.confirmation,
        cache=args.cache.resolve() if args.cache else None,
    )
