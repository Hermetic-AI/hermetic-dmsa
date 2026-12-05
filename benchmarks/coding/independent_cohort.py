"""冻结按仓库分离的新公开任务及修复前的历史。"""

import argparse
from pathlib import Path

from benchmarks.coding.public_cases import candidate, verify
from benchmarks.coding.public_history import history
from benchmarks.coding.public_replay import digest
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError

# 在本轮任何模型答卷之前按公开提交标题选择。
TASKS = (
    ("markupsafe", "0b6bee0", "bug", "dev"),
    ("markupsafe", "391aa07", "feature", "dev"),
    ("itsdangerous", "177196d", "bug", "holdout"),
    ("itsdangerous", "6c58e96", "feature", "holdout"),
)
CATTRS_TASKS = (
    ("cattrs", "304e370", "bug", "holdout"),
    ("cattrs", "2ec13dd", "bug", "holdout"),
    ("cattrs", "6bc4708", "feature", "holdout"),
    ("cattrs", "e9069a9", "feature", "holdout"),
)


def freeze(lab: Path, *, extra: bool = False) -> None:
    """核对父版与修复版，再固定祖先历史和两种噪声条件。"""
    items = []
    for name, ref, kind, split in CATTRS_TASKS if extra else TASKS:
        repo = lab / "sources" / name
        case = candidate(repo, ref, kind)
        check = verify(repo, case)
        if check["status"] != "ready":
            raise DMSAError(f"case failed calibration: {name}/{ref}")
        case["split"] = split
        good, noise = history(repo, case["revision"], case["query"])
        if not good or not noise:
            raise DMSAError(f"history unavailable: {name}/{ref}")
        for condition in ("relevant", "noisy"):
            turns = sorted(
                good + (noise if condition == "noisy" else []), key=lambda t: -t["order"]
            )
            items.append(
                {
                    "case": case,
                    "noise": condition,
                    "history": turns,
                    "history_hash": digest(turns),
                    "reference_status": "missing_human_label",
                    "calibration": {"base": check["base"], "gold": check["gold"]},
                }
            )
    manifest = {
        "items": items,
        "memory_token_budget": 256,
        "output_token_budget": 512,
        "model": "768323a705a0f33cd38def5caecee770759987902659a3fb948458ce163a62fa",
        "selection": "public commit subjects before any solver output",
    }
    path = lab / ("cattrs-plan.json" if extra else "independent-plan.json")
    if path.exists():
        import json

        if json.loads(path.read_bytes()) != manifest:
            raise DMSAError("existing frozen plan differs")
    else:
        write(path, manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--cattrs", action="store_true")
    args = parser.parse_args()
    freeze(args.lab.resolve(), extra=args.cattrs)
