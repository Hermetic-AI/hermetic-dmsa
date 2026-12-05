"""Pair persisted outcomes, freeze a development-only choice and validate the held-out split."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from benchmarks.coding.public_cases import COMMITS
from benchmarks.coding.public_export import portable
from benchmarks.coding.public_latency import measure
from benchmarks.coding.public_replay import BUDGET, POLICIES, digest
from benchmarks.coding.public_snapshot import publish_accepted
from dmsa.gradient.release import evaluate


def paired(base: dict[str, Any], arm: dict[str, Any]) -> dict[str, Any]:
    """Bind two solver judgements with identical task, history and test inputs."""
    for key in (
        "split",
        "repo",
        "task",
        "kind",
        "revision",
        "model",
        "seed",
        "history_hash",
        "noise",
        "test_nodes",
        "baseline_snapshot",
        "candidate_snapshot",
    ):
        if base[key] != arm[key]:
            raise ValueError(f"unmatched {key}")
    row = {
        k: arm[k]
        for k in (
            "split",
            "repo",
            "task",
            "kind",
            "revision",
            "model",
            "seed",
            "history_hash",
            "noise",
        )
    }
    return {
        **row,
        "policy": arm["arm"],
        "baseline_exit": base["test_exit"],
        "candidate_exit": arm["test_exit"],
        "candidate_snapshot": arm["candidate_snapshot"],
        "baseline_prompt_tokens": base["input_tokens"],
        "candidate_prompt_tokens": arm["input_tokens"],
        "baseline_tokens": base["budget_tokens"],
        "candidate_tokens": arm["budget_tokens"],
        "test_hash": digest(arm["test_nodes"] + [arm["task"]]),
        "add_delta_ms": 100
        * (arm["writer"]["add_ms"] - base["writer"]["add_ms"])
        / max(1, arm["writer"]["requests"]),
        "search_delta_ms": arm["search_ms"] - base["search_ms"],
    }


def direction(base: int, new: int) -> str:
    """Classify a paired test outcome."""
    return "rescued" if new < base else "harmed" if new > base else "unchanged"


def results(
    lab: Path, split: str, names: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read completed arms and their independently judged controls."""
    rows = []
    findings = []
    for repo, groups in COMMITS.items():
        for ref in " ".join(groups).split():
            file = lab / "cases" / (repo + "-" + ref + ".json")
            if not file.exists():
                continue
            case = json.loads(file.read_text("utf8"))
            if case["split"] != split:
                continue
            for noise in ("relevant", "noisy"):
                folder = lab / "paired-v2" / split / repo / case["task"] / noise
                arms = {f.stem: json.loads(f.read_text("utf8")) for f in folder.glob("*.json")}
                for name in names:
                    base, new = arms.get("old-old", {}), arms.get(name, {})
                    if (
                        base.get("status") != "ok"
                        or new.get("status") != "ok"
                        or not base.get("candidate_snapshot")
                        or new.get("candidate_snapshot") != base["candidate_snapshot"]
                    ):
                        continue
                    rows.append(paired(base, new))
                    oracle = arms.get("oracle", {})
                    cause = "unlabelled"
                    if oracle.get("status") == "ok" and new["test_exit"]:
                        if oracle["test_exit"]:
                            cause = "unresolved_with_human_evidence"
                        elif not new["writer"]["reference_stored"]:
                            cause = "write_miss"
                        elif not new["reference_retrieved"]:
                            cause = "retrieval_miss"
                        elif not new["reference_delivered"]:
                            cause = "prefix_miss"
                        else:
                            cause = "unresolved_with_delivered_evidence"
                    findings.append(
                        {
                            "task": ref,
                            "repo": repo,
                            "split": split,
                            "old_exit": base["test_exit"],
                            "new_exit": new["test_exit"],
                            "old_prompt_tokens": base["input_tokens"],
                            "new_prompt_tokens": new["input_tokens"],
                            "diagnostic": new.get("diagnostic"),
                            "vs_fixed_prefix": (
                                new["evidence"] != arms["fixed"]["evidence"]
                                if arms.get("fixed", {}).get("status") == "ok"
                                else None
                            ),
                            "vs_fixed_outcome": (
                                direction(arms["fixed"]["test_exit"], new["test_exit"])
                                if arms.get("fixed", {}).get("status") == "ok"
                                else None
                            ),
                            "noise": noise,
                            "kind": case["kind"],
                            "arm": name,
                            "result": direction(base["test_exit"], new["test_exit"]),
                            "cause": cause,
                            "selector_visible": "[observed " in new["evidence"]
                            or "[same check=" in new["evidence"],
                            "prefix_changed": base["evidence"] != new["evidence"],
                            "solver_state": new["edit_status"],
                            "oracle": oracle.get("status", "pending"),
                            "controls": {
                                n: arms[n].get("test_exit")
                                for n in ("none", "control", "new-old", "old-new")
                                if arms.get(n, {}).get("status") == "ok"
                            },
                        }
                    )
    return rows, findings


def report(lab: Path, freeze: bool = False) -> dict[str, Any]:
    """Select on complete development pairs and verify the committed holdout candidate."""
    names = list(POLICIES)
    dev, cases = results(lab, "dev", names)
    groups = defaultdict(list)
    for row in dev:
        groups[row["policy"]].append(row)
    summary: dict[str, Any] = {
        "status": "insufficient_support",
        "development_pairs": len(dev),
        "development_complete": len(dev) == 8 * 2 * len(names),
        "expected_holdout": 64,
    }
    policies = {k: {**v, "max_tokens": BUDGET} for k, v in POLICIES.items()}
    if summary["development_complete"]:
        chosen = max(
            sorted(names, key=lambda p: (p != "fixed", p)),
            key=lambda p: sum(r["baseline_exit"] - r["candidate_exit"] for r in groups[p]),
        )
        decision = {
            "name": chosen,
            "source": dev[0]["candidate_snapshot"],
            "policy_digest": digest(POLICIES[chosen]),
            "model": dev[0]["model"],
            "development_hash": digest(
                [
                    (r["task"], r["noise"], r["policy"], r["baseline_exit"], r["candidate_exit"])
                    for r in dev
                ]
            ),
        }
        lock = lab / "candidate.json"
        if freeze and not lock.exists():
            with lock.open("x", encoding="utf8") as stream:
                json.dump(decision, stream, indent=2)
        if lock.exists():
            if json.loads(lock.read_text("utf8")) != decision:
                raise ValueError("development results changed after freeze")
            holdout, held_cases = results(lab, "holdout", [chosen])
            cases += held_cases
            summary.update(chosen=chosen, holdout_pairs=len(holdout))
            costs = lab / "costs.json"
            if freeze and not costs.exists():
                baseline = Path(json.loads((lab / "baseline.json").read_text("utf8"))["checkout"])
                old = measure(baseline, policies["fixed"])
                new = measure(
                    Path(json.loads((lab / "candidate-source.json").read_text("utf8"))["checkout"]),
                    policies[chosen],
                )
                costs.write_text(
                    json.dumps({"requests": 100, "chosen": chosen, "old": old, "new": new}),
                    encoding="utf8",
                )
            if costs.exists():
                timing = json.loads(costs.read_text("utf8"))
                if timing["chosen"] != chosen:
                    raise ValueError("latency figures refer to another candidate")
                summary["latency"] = timing
                if len(holdout) == 64:
                    for row in holdout:
                        for op in ("add", "search"):
                            key = op + "_p95_ms"
                            row[op + "_delta_ms"] = timing["new"][key] - timing["old"][key]
                    prompt_violations = sum(
                        abs(r["candidate_prompt_tokens"] - r["baseline_prompt_tokens"])
                        > 0.05 * r["baseline_prompt_tokens"]
                        for r in holdout
                    )
                    verdict = evaluate({"rows": dev + holdout, "policies": policies})
                    if prompt_violations:
                        verdict.pop("policy", None)
                        verdict.pop("version", None)
                        verdict.update(
                            status="rejected", reason="actual prompt length differs by more than 5%"
                        )
                    summary.update(verdict, prompt_budget_violations=prompt_violations)
    summary["paired_outcomes"] = {
        n: dict(Counter(f["result"] for f in cases if f["arm"] == n)) for n in names
    }
    summary["slices"] = {}
    for split in ("dev", "holdout"):
        for kind in ("bug", "feature"):
            for noise in ("relevant", "noisy"):
                group = [
                    f
                    for f in cases
                    if (f["split"], f["kind"], f["noise"], f["arm"])
                    == (split, kind, noise, summary.get("chosen", "fixed"))
                ]
                summary["slices"][f"{split}/{kind}/{noise}"] = {
                    "pairs": len(group),
                    "baseline_pass": sum(f["old_exit"] == 0 for f in group),
                    "candidate_pass": sum(f["new_exit"] == 0 for f in group),
                    **{
                        d: sum(f["result"] == d for f in group)
                        for d in ("rescued", "harmed", "unchanged")
                    },
                }
    return {**summary, "cases": cases}


def main() -> None:
    """Run the benchmark stage selected on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument(
        "--output", type=Path, help="also export a portable result with per-task diagnostics"
    )
    args = parser.parse_args()
    data = report(args.lab, args.freeze)
    publish_accepted(args.lab, data)
    out = args.lab / "paired-report.json"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(out)
    if args.output:
        portable(args.lab, data, args.output)
    print(json.dumps({k: v for k, v in data.items() if k not in ("cases", "audits", "slices")}))


if __name__ == "__main__":
    main()
