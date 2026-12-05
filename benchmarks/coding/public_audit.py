"""Replay diagnostic traces and audit pre-task ancestry without giving the judge to the solver."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from benchmarks.coding.public_cases import COMMITS, git
from benchmarks.coding.public_history import history, isolated
from benchmarks.coding.public_history_checks import enrich
from benchmarks.coding.public_replay import BUDGET, POLICIES, codec, window


def patch_id(repo: Path, commit: str) -> str:
    """Fingerprint source changes independently of commit ids, dates and cherry-picks."""
    body = git(
        repo, "show", "--format=", commit, "--", "*.py", ":(exclude)tests/**", ":(exclude)docs/**"
    )
    out = subprocess.run(
        ["git", "patch-id", "--stable"], input=body, cwd=repo, capture_output=True, check=True
    )
    return out.stdout.decode().split()[0] if out.stdout.strip() else ""


def audit(lab: Path, split: str) -> None:
    """Re-read the same immutable writer database and verify the emitted token prefix."""
    current = Path(json.loads((lab / "candidate-source.json").read_text("utf8"))["checkout"])
    final_file = lab / "final-reader.json"
    final = json.loads(final_file.read_text("utf8")) if final_file.exists() else None
    tokenizer = codec()
    fingerprints = {}
    summary = []
    for repo, groups in COMMITS.items():
        src = lab / "sources" / repo
        for ref in " ".join(groups).split():
            case = json.loads((lab / "cases" / (repo + "-" + ref + ".json")).read_text("utf8"))
            if case["split"] != split:
                continue
            rel, noise = history(src, case["revision"], case["query"])
            target = patch_id(src, case["task"])
            for t in rel + noise:
                obj = t["request_id"]
                if obj not in fingerprints:
                    fingerprints[obj] = patch_id(src, obj)
                if target and fingerprints[obj] == target:
                    raise ValueError(f"duplicate target patch in {repo} {ref}")
                if subprocess.run(
                    ["git", "merge-base", "--is-ancestor", obj, case["revision"]], cwd=src
                ).returncode:
                    raise ValueError("non-ancestor in history")
            for level in ("relevant", "noisy"):
                path = lab / "paired-v2" / split / repo / case["task"] / level
                turns = sorted(rel + (noise if level == "noisy" else []), key=lambda t: -t["order"])
                evidence = [enrich(src, t, lab / "historical-tests" / repo) for t in turns]
                with tempfile.TemporaryDirectory() as tmp:
                    db = Path(tmp) / "new.db"
                    isolated(current, "write", db, {"history": evidence})
                    for name, params in POLICIES.items():
                        file = path / (name + ".json")
                        if not file.exists():
                            continue
                        row = json.loads(file.read_text("utf8"))
                        if row.get("status") != "ok":
                            continue
                        got = isolated(
                            current,
                            "read",
                            db,
                            {"policy": {**params, "max_tokens": BUDGET}, "query": case["query"]},
                        )
                        if row["evidence"] != window(tokenizer, got["text"]):
                            raise ValueError(f"prefix mismatch in {repo}/{ref}/{level}/{name}")
                        comparison = {}
                        if final:
                            checked = isolated(
                                Path(final["checkout"]),
                                "read",
                                db,
                                {
                                    "policy": {**params, "max_tokens": BUDGET},
                                    "query": case["query"],
                                },
                            )
                            comparison = {
                                "final_reader": final["source_sha256"],
                                "same_final_prefix": row["evidence"]
                                == window(tokenizer, checked["text"]),
                            }
                        row["diagnostic"] = got["diagnostic"]
                        tmpfile = file.with_suffix(".audit-tmp")
                        tmpfile.write_text(
                            json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8"
                        )
                        tmpfile.replace(file)
                        summary.append(
                            {
                                "repo": repo,
                                "task": ref,
                                "level": level,
                                "arm": name,
                                **got["diagnostic"],
                                **comparison,
                            }
                        )
    (lab / (split + "-audit.json")).write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(f"{len(summary)} prefixes independently reproduced")


def main() -> None:
    """Check allowed history and saved prefixes for a completed split."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--split", choices=("dev", "holdout"), required=True)
    args = parser.parse_args()
    audit(args.lab.resolve(), args.split)


if __name__ == "__main__":
    main()
