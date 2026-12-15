"""反事实评测命令行入口。

一次运行的完整链路:

1. 冻结基线（源码版本、未提交改动、运行环境、检索参数、输入摘要、评分器版本）;
2. 在独立临时库里按题目顺序回放 ``POST /add`` 与 ``POST /search``;
3. 用独立评分器逐点判定、逐题判关系;
4. 计算指标（每项带分子分母）;
5. 落盘原始记录、判定、指标、报告;
6. 可选: 重复运行一致性、归档诊断样例差异、与基线实验组对照。

**评分答案不进入被测系统**: 回放只读题目文件, 答案文件只在评分阶段打开。
"""

from __future__ import annotations

import argparse
import importlib
import json
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.memory_api import report as report_module
from benchmarks.memory_api.arms import all_arms, resolve_arm
from benchmarks.memory_api.baseline import capture_baseline
from benchmarks.memory_api.cli_run import (
    _comparison_from_file,
    _diagnostic_diff,
    _run_once,
    _stable_view,
    all_metrics,
    judge_self_test,
)
from benchmarks.memory_api.conditions import build_registry
from benchmarks.memory_api.errors import MemoryApiEvalError
from benchmarks.memory_api.metrics import verdicts_from_records
from benchmarks.memory_api.metrics_extra import direction_summary
from benchmarks.memory_api.report_directions import collect_arm_rows, write_arm_csv
from benchmarks.memory_api.spec import (
    load_cases,
    load_gold,
    match_gold,
)
from benchmarks.memory_api.verbatim import check_records
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

DATA_DIR = Path(__file__).resolve().parent / "data"
# 题库套件: 开发样例（调过评分规则）与未见确认集（没有参与调规则）。
SUITES: dict[str, tuple[Path, Path]] = {
    "dev": (DATA_DIR / "cases.jsonl", DATA_DIR / "gold.jsonl"),
    "confirmation": (
        DATA_DIR / "confirmation_cases.jsonl",
        DATA_DIR / "confirmation_gold.jsonl",
    ),
    "confirmation-extra": (
        DATA_DIR / "confirmation_extra_cases.jsonl",
        DATA_DIR / "confirmation_extra_gold.jsonl",
    ),
}
DEFAULT_DIAGNOSTIC = DATA_DIR / "diagnostic.json"

def product_import_error() -> str | None:
    """检查被测产品当前能否导入; 不能导入时如实报告, 而不是让评测崩掉。

    共享工作树上其他方向可能正在改代码, 导入失败属于环境状态, 不属于评测
    结论, 因此单独记为「环境不可用」。用 ``import_module`` 而不是 import
    语句, 免得被 lint 的「未使用导入」规则删掉。
    """
    try:
        importlib.import_module("dmsa.mcp_server.http.app")
        importlib.import_module("dmsa.memory")
    except Exception as exc:  # 任何导入异常都算环境不可用
        return f"{type(exc).__name__}: {exc}"
    return None


def main(argv: list[str] | None = None) -> int:
    """命令行入口。"""
    parser = argparse.ArgumentParser(
        prog="python -m benchmarks.memory_api.replay",
        description="反事实评测: 用真实 Add/Search 回放成对题目并独立判分。",
    )
    parser.add_argument("--arm", default="baseline", help="实验组名称（默认 baseline）")
    parser.add_argument("--out-dir", type=Path, default=None, help="输出目录（回放时必填）")
    parser.add_argument(
        "--suite",
        choices=sorted(SUITES),
        default="dev",
        help="题库套件: dev=开发样例, confirmation=未见确认集",
    )
    parser.add_argument("--cases", type=Path, default=None, help="题目文件（只含请求）")
    parser.add_argument("--gold", type=Path, default=None, help="答案文件（只含标准答案）")
    parser.add_argument("--repeat", type=int, default=1, help="重复运行次数（2 用于一致性检查）")
    parser.add_argument("--diagnostic", type=Path, default=None, help="归档诊断样例文件")
    parser.add_argument("--compare", type=Path, default=None, help="与既有基线结果对照的 JSON")
    parser.add_argument(
        "--case",
        action="append",
        default=None,
        help="只跑指定题号（可重复）, 用于复现单个失败案例",
    )
    parser.add_argument(
        "--list-arms", action="store_true", help="只列出实验组与可用性, 不回放"
    )
    args = parser.parse_args(argv)

    if args.list_arms:
        for arm in all_arms():
            LOG.info(
                "arm",
                name=arm.name,
                label=arm.label,
                stage=arm.stage,
                available=arm.available,
                reason=arm.unavailable_reason,
            )
        return 0
    if args.out_dir is None:
        parser.error("--out-dir is required unless --list-arms is used")

    arm = resolve_arm(args.arm)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    suite_cases, suite_gold = SUITES[args.suite]
    cases_path = args.cases or suite_cases
    gold_path = args.gold or suite_gold
    import_error = product_import_error()
    freeze = capture_baseline(cases_path=cases_path, gold_path=gold_path, arm=arm.name)
    payload: dict[str, Any] = {
        "official_score": None,
        "evaluation_type": report_module.EVALUATION_TYPE,
        "arm": arm.to_dict(),
        "suite": args.suite,
        "baseline_freeze": freeze,
    }
    if not arm.available:
        payload["status"] = "unavailable"
        payload["caveats"] = [f"实验组 {arm.name} 未接入: {arm.unavailable_reason}"]
        (out_dir / "results.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
        report_module.write_report(out_dir / "report.md", payload)
        LOG.info("arm unavailable", arm=arm.name, reason=arm.unavailable_reason)
        return 0

    if import_error is not None:
        payload["status"] = "environment_unavailable"
        payload["caveats"] = [
            f"被测产品当前无法导入, 本次没有产生任何实验数字: {import_error}",
            "这属于工作副本状态, 不是评测结论; 修好后重跑同一条命令",
        ]
        (out_dir / "results.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
        report_module.write_report(out_dir / "report.md", payload)
        LOG.info("environment unavailable", reason=import_error)
        return 0

    suite_cases, suite_gold = SUITES[args.suite]
    cases_path = args.cases or suite_cases
    gold_path = args.gold or suite_gold
    cases = load_cases(cases_path)
    gold = load_gold(gold_path)
    if args.case:
        cases = [case for case in cases if case.case_id in set(args.case)]
        if not cases:
            raise MemoryApiEvalError(f"no case matched: {args.case}")
        gold = {key: value for key, value in gold.items() if key in {c.case_id for c in cases}}
    match_gold(cases, gold)

    with tempfile.TemporaryDirectory(prefix="memory-api-eval-") as tmp:
        workdir = Path(tmp)
        records, verdicts, features_observed = _run_once(cases, gold, workdir, arm.env())
        repeat_payload: dict[str, Any] | None = None
        if args.repeat > 1:
            second_records, second_verdicts, _ = _run_once(
                cases, gold, workdir, arm.env()
            )
            differences = []
            first_view = _stable_view(records)
            second_view = _stable_view(second_records)
            for index, (left, right) in enumerate(zip(first_view, second_view, strict=False)):
                if left != right:
                    differences.append(f"第 {index} 条记录不一致: {left} vs {right}")
            if len(first_view) != len(second_view):
                differences.append("两次运行的记录条数不同")
            repeat_payload = {
                "summary": "两次运行结果一致" if not differences else "两次运行结果不一致",
                "differences": differences,
                "record_count": len(first_view),
                "verdict_signature": [verdict.passed for verdict in verdicts],
                "second_verdict_signature": [verdict.passed for verdict in second_verdicts],
            }
        diagnostic_payload = None
        if args.diagnostic is not None:
            diagnostic_payload = _diagnostic_diff(args.diagnostic, workdir)

    recomputed = verdicts_from_records(cases, gold, records)
    findings = check_records(records)
    metrics = all_metrics(verdicts, records, findings)
    recomputed_metrics = all_metrics(recomputed, records, findings)
    same_metrics = [metric.to_dict() for metric in metrics] == [
        metric.to_dict() for metric in recomputed_metrics
    ]
    comparison = (
        _comparison_from_file(args.compare, verdicts, records) if args.compare else None
    )

    payload.update(
        {
            "status": "completed",
            "corpus": {
                "cases": len(cases),
                "probes": sum(len(case.left.searches) + len(case.right.searches) for case in cases),
                "families": sorted({case.family for case in cases}),
                "relations": sorted({case.relation for case in cases}),
            },
            "metrics": [metric.to_dict() for metric in metrics],
            "cases": [verdict.to_dict() for verdict in verdicts],
            "directions": direction_summary(cases, verdicts),
            "features_observed": features_observed,
            "span_findings": [finding.to_dict() for finding in findings],
            "judge_self_test": judge_self_test(),
            "arms": [item.to_dict() for item in all_arms()],
            "recompute_from_records_identical": same_metrics,
            "repeat_check": repeat_payload,
            "diagnostic_diff": diagnostic_payload,
            "comparison": comparison,
            "caveats": [
                "本地产物是接口层代理指标, 不能换算成外部 Agent 的任务成功率",
                "official_score 恒为 null",
                "题量为构造题, 小样本不能外推到生产分布",
                "额外检索次数与内部补查次数未测: 双接口不暴露检索计数",
                "额外模型调用成本未测: 第一阶段不启用出题或判定模型",
                "每个有效题的审核成本未测: 第一阶段没有草案审核环节",
                "工作副本可能正在被其他方向并行修改, 结果只对应该次源码摘要",
            ],
            "reproduce": (
                "python -m benchmarks.memory_api.replay --arm "
                f"{arm.name} --out-dir <dir> --repeat 2"
            ),
        }
    )
    report_module.write_records(out_dir / "records.jsonl", records)
    report_module.write_verdicts(out_dir / "verdicts.jsonl", verdicts)
    report_module.write_summary_csv(out_dir / "summary.csv", metrics)
    report_module.write_direction_csv(out_dir / "directions.csv", payload["directions"])
    registry = build_registry(cases, gold, verdicts, records)
    (out_dir / "conditions.jsonl").write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in registry) + "\n",
        encoding="utf8",
    )
    arm_rows = collect_arm_rows(out_dir)
    write_arm_csv(out_dir / "arms.csv", arm_rows)
    payload["arms"] = arm_rows
    payload["arm_status"] = [item.to_dict() for item in all_arms()]
    # .jsonl 被仓库 .gitignore 排除, 因此另存一份数组形式便于入库与核验。
    (out_dir / "records.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    (out_dir / "results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    report_module.write_report(out_dir / "report.md", payload)
    LOG.info(
        "memory api evaluation finished",
        arm=arm.name,
        cases=len(cases),
        passed=sum(1 for verdict in verdicts if verdict.passed),
        output=str(out_dir),
    )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
