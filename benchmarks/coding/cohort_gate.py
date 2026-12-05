"""合并独立队列的冻结配对结果并重新运行 RSI 门禁。"""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from benchmarks.coding.public_replay import digest
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.gradient.release import evaluate


def run(first: Path, second: Path, output: Path) -> None:
    """拒绝不完整队列、重复任务和模型不一致的输入。"""
    reports = [json.loads(path.read_bytes()) for path in (first, second)]
    if any(not report.get("complete") or not report.get("gate_rows") for report in reports):
        raise DMSAError("incomplete independent cohort")
    rows = [row for report in reports for row in report["gate_rows"]]
    decision = evaluate(
        {
            "policies": {"dmsa": asdict(RetrievalPolicy().changed(applicability=1).search)},
            "rows": rows,
        }
    )
    write(
        output,
        {"inputs": [digest(report) for report in reports], "rows": rows, "decision": decision},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.first, args.second, args.output)
