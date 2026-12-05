"""Run an independently sourced human-pointer control with identical history in all arms."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from urllib.request import urlopen

from benchmarks.coding.public_cases import checkout, git
from benchmarks.coding.public_history import history, isolated
from benchmarks.coding.public_history_checks import enrich
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET, POLICIES, codec, window
from benchmarks.coding.public_solver import solve, version

# Each public report identifies pre-fix code. None of the proposed fixes enters the prompt.
POINTERS = {
    "click": (
        "pallets/click",
        2110,
        "90a2973",
        "0c85d80b07742b9f9ed4d583d694c37fce1d1292",
        "src/click/testing.py",
        408,
        408,
    ),
    "babel": (
        "python-babel/babel",
        1307,
        "01a520a",
        "95d2f60e185781c7f0f191f50db4ac85d2c6a929",
        "babel/messages/catalog.py",
        1049,
        1050,
    ),
}


def run(lab: Path, project: str) -> None:
    """Keep issue-selected lines and ordinary ancestors available to every reader."""
    slug, number, case_ref, ref, file, first, last = POINTERS[project]
    issue = f"https://github.com/{slug}/issues/{number}"
    repo = lab / "sources" / project
    case = json.loads((lab / "cases" / (project + "-" + case_ref + ".json")).read_text("utf8"))
    parent = case["revision"]
    url = f"https://github.com/{slug}/blob/{ref}/{file}#L{first}"
    if last != first:
        url += f"-L{last}"
    subprocess.run(["git", "merge-base", "--is-ancestor", ref, parent], cwd=repo, check=True)
    lines = git(repo, "show", ref + ":" + file).decode().splitlines()[first - 1 : last]
    quote = "\n".join(line.strip() for line in lines)
    with urlopen(issue, timeout=20) as response:
        body = response.read().decode("utf8")
    if url not in body and not (ref[:7] in body and all(line.strip() in body for line in lines)):
        raise ValueError("public issue no longer identifies the source")
    pointer = f"{file}:{first}\n{quote}"
    human = {
        "request_id": ref,
        "session_id": ref,
        "order": 9999,
        "messages": [{"role": "tool", "content": pointer}],
    }
    rel, noise = history(repo, parent, case["query"])
    relevant = [human, *[enrich(repo, t, lab / "historical-tests" / project) for t in rel]]
    noise = [enrich(repo, t, lab / "historical-tests" / project) for t in noise]
    rows = []
    tokenizer = codec()
    model = version()
    sealed = {
        k: Path(json.loads((lab / (k + ".json")).read_text("utf8"))["checkout"])
        for k in ("baseline", "candidate-source")
    }
    save = lab / ("human-pointer-" + project + ".json")
    for level, turns in (
        ("relevant", relevant),
        ("noisy", sorted(relevant + noise, key=lambda t: -t["order"])),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            for label, package, policy in (
                ("old", "baseline", "fixed"),
                ("new", "candidate-source", "slots"),
                ("oracle", "candidate-source", "slots"),
                ("control", "candidate-source", "slots"),
            ):
                row = {
                    "arm": label,
                    "noise": level,
                    "repo": project,
                    "task": case["task"],
                    "model": model,
                    "source": url,
                    "pointer_issue": issue,
                    "quote": quote,
                }
                root = sealed[package]
                db = Path(tmp) / (label + ".sqlite")
                written = isolated(root, "write", db, {"history": turns, "reference": quote})
                retrieved = isolated(
                    root,
                    "read",
                    db,
                    {"query": case["query"], "policy": {**POLICIES[policy], "max_tokens": BUDGET}},
                )
                text = retrieved["text"]
                if label == "oracle":
                    text = pointer
                elif label == "control":
                    text = "\n".join(t["messages"][0]["content"] for t in turns if t is not human)
                evidence = window(tokenizer, text)
                with tempfile.TemporaryDirectory() as trial:
                    checkout(repo, parent, Path(trial))
                    row.update(
                        solve(Path(trial), case["query"], project, evidence, model, lab / "cache")
                    )
                    code, detail = judge(repo, case, Path(trial), row["edit_status"])
                row.update(
                    test_exit=code,
                    detail=detail,
                    reference_stored=written["reference_stored"],
                    reference_retrieved=quote in retrieved["text"],
                    reference_delivered=quote in evidence,
                    tokens=len(tokenizer.encode(evidence).ids),
                    history=[t["request_id"] for t in turns],
                )
                rows.append(row)
                save.write_text(json.dumps(rows, indent=2), encoding="utf8")
                print(level, label, code, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--repo", choices=tuple(POINTERS), required=True)
    args = parser.parse_args()
    run(args.lab.resolve(), args.repo)
