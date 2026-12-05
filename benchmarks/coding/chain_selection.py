"""仅用探索仓选择一个策略，再以完全独立的确认仓验证发布门禁。"""

import argparse
import json
from pathlib import Path

from benchmarks.coding.chain_trials import MODES
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError
from dmsa.gradient.release import evaluate


def selection(pilot: dict, confirmation: dict) -> dict:
    """从同一冻结模型和预算的逐题回执重建固定、单入口、双位置三组配对。"""
    for field in ("model", "code_sha256", "source_budget", "history_budget", "output_limit"):
        if pilot[field] != confirmation[field]:
            raise DMSAError(f"mismatched experiment field: {field}")
    rows = []
    for report, split in ((pilot, "dev"), (confirmation, "holdout")):
        receipts = {}
        for r in report["receipts"]:
            if r["split"] != "holdout":
                continue
            key = (r["repo"], r["task"], r["noise"], r["arm"])
            if key in receipts:
                raise DMSAError("duplicate solver receipt")
            receipts[key] = r
        for gate in report["gate_rows"]:
            if gate["split"] != "holdout":
                continue
            key = (gate["repo"], gate["task"], gate["noise"])
            base = receipts[(*key, "fixed")]
            for arm in MODES:
                r = receipts[(*key, arm)]
                if (
                    r["source_tokens"] != report["source_budget"]
                    or r["evidence_tokens"] != report["history_budget"]
                    or r["output_tokens"] > report["output_limit"]
                ):
                    raise DMSAError("solver receipt outside declared budget")
                rows.append(
                    {
                        **gate,
                        "split": split,
                        "policy": arm,
                        "baseline_exit": base["test_exit"],
                        "candidate_exit": r["test_exit"],
                        "baseline_tokens": base["input_tokens"] + base["output_tokens"],
                        "candidate_tokens": r["input_tokens"] + r["output_tokens"],
                        "add_delta_ms": r["add_ms"] - base["add_ms"],
                        "search_delta_ms": r["search_ms"] - base["search_ms"],
                    }
                )
    return evaluate(
        {
            "policies": {
                arm: {"diagnostic_weight": 0.0, "history_chain": mode}
                for arm, mode in MODES.items()
            },
            "rows": rows,
        }
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pilot", "confirmation", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    write(
        args.output,
        selection(
            json.loads(args.pilot.read_text("utf8")),
            json.loads(args.confirmation.read_text("utf8")),
        ),
    )
