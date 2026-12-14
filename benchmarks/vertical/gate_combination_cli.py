"""组合弃答门命令行入口；从 gate_combination.py 拆出以遵守行数限制."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from benchmarks.vertical.answer_replay import load_evidence
from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.gate import DEFAULT_MIN_COVERAGE
from benchmarks.vertical.gate_combination import build_report
from benchmarks.vertical.gate_eval import median_top1
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.gate_combination_cli")


def main() -> int:
    """读取一个或多个 QA 报告，输出组合门 JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-results", action="append", required=True)
    parser.add_argument("--hits-dump", required=True)
    parser.add_argument("--evidence", default=None)
    parser.add_argument("--output", required=True)
    parser.add_argument("--source-arm", default="hybrid_evidence")
    parser.add_argument("--dump-arm", default="hybrid")
    parser.add_argument("--coverage-threshold", type=float, default=DEFAULT_MIN_COVERAGE)
    parser.add_argument("--score-threshold", type=float, default=None)
    parser.add_argument("--max-chars", type=int, default=1200)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    reports = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.qa_results]
    dump_rows = [
        json.loads(line)
        for line in Path(args.hits_dump).read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    selected = [row for row in dump_rows if row.get("arm") == args.dump_arm]
    threshold = args.score_threshold
    if threshold is None:
        threshold = round(median_top1(selected), 6)
    evidence_rows = load_evidence(args.evidence) if args.evidence else None
    evidence_sha = None
    if args.evidence:
        evidence_sha = hashlib.sha256(Path(args.evidence).read_bytes()).hexdigest()
        for report, path in zip(reports, args.qa_results, strict=True):
            recorded = report.get("run_metadata", {}).get("evidence_sha256")
            if recorded and recorded != evidence_sha:
                raise VerticalEvalError(f"evidence SHA mismatch for {path}")
    result = build_report(
        reports, dump_rows, source_arm=args.source_arm, dump_arm=args.dump_arm,
        evidence_rows=evidence_rows, evidence_sha256=evidence_sha,
        coverage_threshold=args.coverage_threshold, score_threshold=threshold,
        max_chars=args.max_chars, score_threshold_source=(
            "unlabeled_median_top1" if args.score_threshold is None else "cli"
        ),
    )
    result["run_metadata"] = {
        "qa_results": args.qa_results, "hits_dump": args.hits_dump,
        "evidence": args.evidence, "official_score": None,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _logger.info("gate combination written", json=str(output), models=len(result["models"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
