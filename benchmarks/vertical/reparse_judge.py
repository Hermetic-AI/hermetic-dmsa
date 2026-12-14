"""对已落盘 smoke 结果的 judge raw 做离线重解析.

用途：judge 解析器修复后，无需重新调用模型即可得到新口径的汇总。
**不覆盖**输入文件：输出文件名追加 ``-reparsed``，并在 metadata 记录来源与
``judge_reparsed=True``。只改 ``judge.verdict``，其余字段原样保留。

用法::

    python -m benchmarks.vertical.reparse_judge \
        benchmarks/results/vertical-locomo-zh-qa-smoke-1206.json
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.multi_report import aggregate, markdown
from benchmarks.vertical.qa_judge import parse_verdict
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.reparse_judge")


def reparse(report: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """复制报告并重判所有 ``arms.*.judge``；返回 (新报告, 更新条数)."""
    updated = 0
    for row in report.get("rows", []):
        for values in row.get("arms", {}).values():
            judge = values.get("judge")
            if not isinstance(judge, dict) or "raw" not in judge:
                continue
            verdict = parse_verdict(judge.get("raw"))
            if verdict != judge.get("verdict"):
                judge["previous_verdict"] = judge.get("verdict")
                judge["verdict"] = verdict
                updated += 1
    arms = tuple(report["run_metadata"]["arms"])
    report["metrics"] = aggregate(report["rows"], arms)
    report["run_metadata"]["judge_reparsed"] = True
    report["run_metadata"]["judge_reparse_note"] = (
        "offline re-parse of stored judge.raw with Chinese/first-marker support; "
        "no new model calls; original JSON unchanged"
    )
    return report, updated


def main() -> int:
    """解析参数、重判并写新文件."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", help="一个或多个 smoke 结果 JSON")
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    for name in args.inputs:
        source = Path(name)
        report = json.loads(source.read_text(encoding="utf-8"))
        new_report, updated = reparse(copy.deepcopy(report))
        target = source.with_name(f"{source.stem}-reparsed{source.suffix}")
        target.write_text(
            json.dumps(new_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        target.with_suffix(".md").write_text(markdown(new_report), encoding="utf-8")
        _logger.info(
            "reparsed judge verdicts",
            source=str(source),
            target=str(target),
            updated=updated,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
