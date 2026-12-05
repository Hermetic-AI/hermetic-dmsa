"""检查冻结队列的历史来源进入候选及模型窗口的情况。"""

import argparse
import json
import re
import tempfile
from pathlib import Path

from benchmarks.coding.chain_http import _http
from benchmarks.coding.public_replay import digest
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError

REQUEST = re.compile(r"\[request=([^\s\]]+)")


def run(plan_path: Path, report_path: Path, output: Path) -> None:
    """祖先历史的主题相关组只是代理标签，人工标签缺席单独记录。"""
    plan = json.loads(plan_path.read_bytes())
    report = json.loads(report_path.read_bytes())
    if report["plan"] != digest(plan) or not report["complete"]:
        raise DMSAError("paired report does not match frozen plan")
    relevant = {
        item["case"]["task"]: {turn["request_id"] for turn in item["history"]}
        for item in plan["items"]
        if item["noise"] == "relevant"
    }
    records = []
    for item in plan["items"]:
        case = item["case"]
        row = next(
            r for r in report["rows"] if r["task"] == case["task"] and r["noise"] == item["noise"]
        )
        all_ids = {turn["request_id"] for turn in item["history"]}
        rel = relevant[case["task"]]
        if not rel <= all_ids or digest(item["history"]) != item["history_hash"]:
            raise DMSAError("history identity mismatch")
        record = {
            "task": case["task"],
            "repo": case["repo"],
            "kind": case["kind"],
            "noise": item["noise"],
            "oracle": "missing_human_label",
            "arms": {},
        }
        for name, flag in (("baseline", 0), ("dmsa", 1)):
            with tempfile.TemporaryDirectory() as tmp:
                raw, _, _ = _http(item["history"], case, 0, Path(tmp), applicability=flag)
            saved = row["arms"][name]["evidence"]
            raw_ids = set(REQUEST.findall(raw))
            delivered = set(REQUEST.findall(saved))
            if not delivered <= raw_ids or not raw_ids <= all_ids:
                raise DMSAError("retrieved source ids differ from frozen run")
            record["arms"][name] = {
                "proxy_relevant_total": len(rel),
                "proxy_relevant_retrieved": len(raw_ids & rel),
                "proxy_relevant_delivered": len(delivered & rel),
                "noise_retrieved": len(raw_ids - rel),
                "noise_delivered": len(delivered - rel),
                "retrieved_ids": sorted(raw_ids),
                "delivered_ids": sorted(delivered),
                "task_passed": row["arms"][name]["pass"],
            }
        records.append(record)
    write(
        output,
        {
            "plan": report["plan"],
            "source_report": digest(report),
            "label_note": "subject overlap is a retrieval proxy, not a human relevance label",
            "rows": records,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan", "report", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(*(path.resolve() for path in vars(args).values()))
