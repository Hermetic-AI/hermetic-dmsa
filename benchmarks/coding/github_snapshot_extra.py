"""对冻结的第二批公开快照构造父子回放并进行测试预检。"""

import argparse
import importlib.metadata
import json
from pathlib import Path

from benchmarks.coding.github_snapshot_cases import create
from benchmarks.coding.public_cases import candidate, verify
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError


def run(lab: Path) -> None:
    """顺序预检，不按候选策略触发情况筛选。"""
    results = Path("benchmarks/results")
    selection = json.loads((results / "keyword-holdout-snapshot-selection-v2.json").read_bytes())
    report_path = results / "keyword-holdout-snapshot-preflight-v2.json"
    report = (
        json.loads(report_path.read_bytes())
        if report_path.exists()
        else {
            "dependencies": {
                p: importlib.metadata.version(p) for p in ("Werkzeug", "itsdangerous", "blinker")
            },
            "rows": [],
        }
    )
    done = {r["original_child"] for r in report["rows"]}
    for item in selection["items"]:
        if item["sha"] in done:
            continue
        root = lab / "snapshot-cases" / item["sha"] / item["repo"]
        if root.exists():
            raise DMSAError("partial snapshot requires inspection: " + str(root))
        mapping = create(root, item)
        case = candidate(root, mapping["synthetic_child"], item["kind"])
        check = verify(root, case)
        report["rows"].append({**mapping, "case": case, "preflight": check})
        write(report_path, report)


def retry(lab: Path) -> None:
    """保留首次环境错误，重跑补齐依赖后的预检。"""
    results = Path("benchmarks/results")
    old = json.loads((results / "keyword-holdout-snapshot-preflight-v2.json").read_bytes())
    packages = ("Werkzeug", "itsdangerous", "blinker", "ephemeral-port-reserve")
    dependencies = {p: importlib.metadata.version(p) for p in packages}
    rows = []
    for item in old["rows"]:
        root = lab / "snapshot-cases" / item["original_child"] / item["case"]["repo"]
        rows.append({**item, "preflight": verify(root, item["case"])})
        write(
            results / "keyword-holdout-snapshot-preflight-v2-deps.json",
            {"dependencies": dependencies, "rows": rows},
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retry-preflight", action="store_true")
    options = parser.parse_args()
    lab = Path("../.experiments/goal-independent").resolve()
    (retry if options.retry_preflight else run)(lab)
