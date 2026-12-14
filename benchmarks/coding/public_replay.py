"""Replay real fixes with a frozen writer, reader and local solver, one resumable case per arm."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from benchmarks.coding.budget_contract import DEFAULT_EVIDENCE_BUDGET
from benchmarks.coding.public_cases import COMMITS, checkout
from benchmarks.coding.public_history import history, isolated
from benchmarks.coding.public_history_checks import enrich
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_oracle import reference
from benchmarks.coding.public_solver import MODEL, URL, solve, version

POLICIES = {
    "fixed": {"diagnostic_weight": 0.0},
    "exact": {"diagnostic_weight": 1.0},
    "observed": {"diagnostic_weight": 1.0, "observation_weight": 1.0},
    "slots": {"diagnostic_weight": 1.0, "observation_weight": 1.0, "slot_packing": 1},
}
BUDGET = DEFAULT_EVIDENCE_BUDGET


def digest(obj: Any) -> str:
    """Hash a canonical JSON value for replay checks."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def codec():
    """Use the local model's vocabulary and merges, including GPT-style byte handling."""
    from tokenizers import Regex, Tokenizer, decoders, models, pre_tokenizers

    with urlopen(
        Request(URL + "show", data=json.dumps({"model": MODEL, "verbose": True}).encode()),
        timeout=20,
    ) as resp:
        meta = json.load(resp)["model_info"]
    vocab = {t: i for i, t in enumerate(meta["tokenizer.ggml.tokens"])}
    merges = [tuple(s.split(" ", 1)) for s in meta["tokenizer.ggml.merges"]]
    tokenizer = Tokenizer(models.BPE(vocab, merges))
    tokenizer.pre_tokenizer = pre_tokenizers.Sequence(
        [
            pre_tokenizers.Split(
                Regex(
                    r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}|"
                    r" ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
                ),
                behavior="isolated",
            ),
            pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False),
        ]
    )
    tokenizer.decoder = decoders.ByteLevel()
    return tokenizer


def window(tokenizer, text: str) -> str:
    """Keep the same model-token allowance in every arm."""
    ids = tokenizer.encode(text).ids[:BUDGET]
    text = tokenizer.decode(ids).rstrip("\ufffd")
    # Neutral fixed padding for short/no-memory arms. Record true content lengths separately.
    return text + "\n" + " ." * max(0, BUDGET - len(tokenizer.encode(text + "\n").ids))


def run_case(
    lab: Path, case: dict[str, Any], model_hash: str, tokenizer, chosen: list[str]
) -> None:
    """Run both noise levels and record each completed independent judgement."""
    candidate = json.loads((lab / "candidate-source.json").read_text("utf8"))
    root = Path(candidate["checkout"])
    baseline = json.loads((lab / "baseline.json").read_text("utf8"))
    old = Path(baseline["checkout"])
    repo = lab / "sources" / case["repo"]
    rel, noise = history(repo, case["revision"], case["query"])
    rel = [enrich(repo, t, lab / "historical-tests" / case["repo"]) for t in rel]
    noise = [enrich(repo, t, lab / "historical-tests" / case["repo"]) for t in noise]
    for level in ("relevant", "noisy"):
        turns = sorted(rel + (noise if level == "noisy" else []), key=lambda r: -r["order"])
        human = reference(lab, repo, case, turns)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            writers = {}
            for name, src in (("old", old), ("new", root)):
                writers[name] = isolated(
                    src, "write", dest / (name + ".db"), {"history": turns, "reference": human}
                )
            old_policy = {**POLICIES["fixed"], "max_tokens": BUDGET}
            arms = [
                ("old-old", "old", old, old_policy),
                ("new-old", "new", old, old_policy),
                ("old-new", "old", root, {**POLICIES[chosen[-1]], "max_tokens": BUDGET}),
            ]
            arms += [(p, "new", root, {**POLICIES[p], "max_tokens": BUDGET}) for p in chosen]
            arms += [(p, "new", root, {}) for p in ("none", "control", "oracle")]
            for label, writer, reader, policy in arms:
                out = (
                    lab
                    / "paired-v2"
                    / case["split"]
                    / case["repo"]
                    / case["task"]
                    / level
                    / (label + ".json")
                )
                out.parent.mkdir(parents=True, exist_ok=True)
                identity = digest(
                    [
                        candidate["source_sha256"],
                        baseline["source_sha256"],
                        model_hash,
                        case["task"],
                        case["nodes"],
                        level,
                        turns,
                        policy,
                        label,
                        ({"decision": "insufficient_history"} if human == "" else human or ""),
                        BUDGET,
                    ]
                )
                previous = json.loads(out.read_text("utf8")) if out.exists() else {}
                if previous.get("identity") == identity and previous.get("status") in (
                    "ok",
                    "missing",
                    "abstained",
                ):
                    continue
                row = {k: case[k] for k in ("split", "repo", "kind", "task", "revision", "query")}
                row.update(
                    identity=identity,
                    candidate_snapshot=candidate["source_sha256"],
                    arm=label,
                    noise=level,
                    seed=42,
                    model=model_hash,
                    writer=writers[writer],
                    baseline_snapshot=baseline["source_sha256"],
                    history_hash=digest(turns),
                    history_commits=[r["request_id"] for r in turns],
                    test_nodes=case["nodes"],
                )
                try:
                    if label == "oracle" and not human:
                        row.update(
                            status="missing" if human is None else "abstained",
                            reason="no human label"
                            if human is None
                            else "reviewer found insufficient evidence",
                        )
                    else:
                        found = (
                            {"text": "", "search_ms": 0, "ids": []}
                            if label in ("none", "control", "oracle")
                            else isolated(
                                reader,
                                "read",
                                dest / (writer + ".db"),
                                {"policy": policy, "query": case["query"]},
                            )
                        )
                        if label == "oracle":
                            found["text"] = human
                        if label == "control" and turns:
                            # Keep the same history but include only its commit subjects.
                            found["text"] = "\n".join(t["messages"][0]["content"] for t in turns)
                        evidence = window(tokenizer, found["text"])
                        row.update(
                            reference_retrieved=bool(human) and human in found["text"],
                            reference_delivered=bool(human) and human in evidence,
                            evidence=evidence,
                            content_tokens=min(BUDGET, len(tokenizer.encode(found["text"]).ids)),
                            budget_tokens=len(tokenizer.encode(evidence).ids),
                            search_ms=found["search_ms"],
                            returned_ids=found["ids"],
                            diagnostic=found.get("diagnostic"),
                        )
                        with tempfile.TemporaryDirectory() as trial:
                            checkout(repo, case["revision"], Path(trial))
                            report = solve(
                                Path(trial),
                                case["query"],
                                case["repo"],
                                evidence,
                                model_hash,
                                lab / "cache",
                            )
                            code, details = judge(repo, case, Path(trial), report["edit_status"])
                        row.update(
                            report,
                            test_exit=code,
                            detail=details,
                            status="ok" if code in (0, 1) else "infra",
                        )
                except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                    row.update(status="infra", detail=str(exc))
                temp = out.with_suffix(".tmp")
                temp.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8")
                temp.replace(out)
                print(
                    case["repo"],
                    case["task"][:7],
                    level,
                    label,
                    row["status"],
                    row.get("test_exit"),
                    flush=True,
                )


def main() -> None:
    """Run the benchmark stage selected on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    args = parser.parse_args()
    lab = args.lab.resolve()
    model_hash = version()
    tokenizer = codec()
    if args.split == "holdout":
        frozen = json.loads((lab / "candidate.json").read_text("utf8"))
        if (
            frozen["source"]
            != json.loads((lab / "candidate-source.json").read_text("utf8"))["source_sha256"]
            or frozen["model"] != model_hash
            or digest(POLICIES[frozen["name"]]) != frozen["policy_digest"]
        ):
            raise ValueError("frozen candidate differs from this runner")
        chosen = [frozen["name"]]
    else:
        chosen = list(POLICIES)
    expected = [
        lab / "cases" / (repo + "-" + ref + ".json")
        for repo, groups in COMMITS.items()
        for ref in " ".join(groups).split()
    ]
    for file in sorted(expected):
        data = json.loads(file.read_text("utf8"))
        if data["split"] == args.split and data["status"] == "ready":
            run_case(lab, data, model_hash, tokenizer, chosen)


if __name__ == "__main__":
    main()
