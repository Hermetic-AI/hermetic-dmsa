"""评测有效性自检统一入口（goal 提示词 P0-B）: 一条命令汇总九项停机类体检.

单项检查在 :mod:`benchmarks.coding.precheck_checks`; 本模块负责按输入组装、
汇总 ``ok_to_spend_budget``（任一停机类 fail 即 false）与 CLI 落盘。输入缺失
如实记 not_applicable 并写明怎么补; 全部缺失时 ``ok_to_spend_budget=true``
没有体检意义（``n_applicable=0``）。不修复、不发起模型调用。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.coding.precheck_checks import (
    MISSING_INPUT,
    _read_json,
    check_budget,
    check_contrast,
    check_eligibility,
    check_evidence_join,
    check_fingerprint,
    check_manifest,
    check_registry,
    check_result,
    check_visibility,
)
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def _arm_table(name: str) -> dict[str, tuple[int, int, str, str]] | None:
    """按名字取臂表; ``budget``（缺省）返回 None 表示用预算消融的臂表."""
    if name == "pilot":
        from benchmarks.coding.pilot_arms import PILOT_ARMS  # 延迟导入避免环

        return dict(PILOT_ARMS)
    return None


def run(inputs: dict[str, Any]) -> dict[str, Any]:
    """跑全部体检项并汇总; 任一停机类 fail → ok_to_spend_budget=false.

    ``purpose``（blind / development）决定登记表检查的口径; ``arm_table`` 是
    实验自己的臂表（缺省用预算消融臂表）。
    """
    result = _read_json(inputs.get("result_path"))
    plan = _read_json(inputs.get("plan_path"))
    purpose = str(inputs.get("purpose") or "blind")
    checks = [
        check_budget(inputs.get("arms"), table=inputs.get("arm_table")),
        check_registry(plan, inputs.get("registry_path"), purpose=purpose),
        check_manifest(inputs.get("manifest_path")),
        check_result(result, inputs.get("result_path")),
        check_evidence_join(
            inputs.get("qa_path"),
            inputs.get("evidence_path"),
            inputs.get("retrieval_path"),
            inputs.get("fingerprint"),
        ),
        check_visibility(_read_json(inputs.get("visibility_path"))),
        check_contrast(_read_json(inputs.get("contrast_path"))),
        check_eligibility(_read_json(inputs.get("eligibility_path"))),
        check_fingerprint(result, inputs.get("fingerprint")),
    ]
    stop_fail = [c["name"] for c in checks if c["stop_class"] and c["status"] == "fail"]
    # 停机类检查里没拿到 pass 的（unknown / 缺输入）单列: ok 只代表「未发现停机类
    # 失败」, 不代表这些项体检过; 花预算前应当先把这张清单清空或逐项说明。
    unverified = [
        f"{c['name']}:{c['status']}" for c in checks if c["stop_class"] and c["status"] != "pass"
    ]
    applicable = sum(1 for c in checks if c["status"] != MISSING_INPUT)
    return {
        "schema_version": 1,
        "purpose": "评测有效性自检统一入口",
        "official_score": None,
        "checks": checks,
        "stop_failures": stop_fail,
        "unverified_stop_checks": unverified,
        "n_applicable": applicable,
        # 没有任何可体检项时 true 只代表「未发现停机类失败」, 不代表「体检过」
        "ok_to_spend_budget": not stop_fail,
        "verdict": (
            "全部输入缺失时本报告无体检意义; ok_to_spend_budget=true 且 n_applicable>0"
            "才说明各项输入通过了停机类检查。official_score 恒为 null。"
        ),
    }


def main() -> None:
    """按命令行汇集体检项并落盘 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan", type=Path, default=None, help="冻结计划文件（items[].case.repo/revision）"
    )
    parser.add_argument("--arms", default="", help="逗号分隔的臂名（走预算契约预检）")
    parser.add_argument(
        "--arm-table",
        choices=("budget", "pilot"),
        default="budget",
        help="臂表: budget=预算消融臂表; pilot=机制预试验臂表（档位走同一契约）",
    )
    parser.add_argument(
        "--purpose",
        choices=("blind", "development"),
        default="blind",
        help="实验用途: blind=首次盲验（计划题不得已查看）; "
        "development=预试验/调参（计划题必须是开发题, 保留题一律拦下）",
    )
    parser.add_argument("--registry", type=Path, default=None, help="任务登记表 JSON")
    parser.add_argument("--manifest", type=Path, default=None, help="运行清单 JSON")
    parser.add_argument(
        "--result", type=Path, default=None, help="实验结果文件（rows/groups/run_metadata）"
    )
    parser.add_argument("--qa", type=Path, default=None, help="QA 行文件（join 校验）")
    parser.add_argument("--evidence", type=Path, default=None, help="证据 JSONL（join 校验）")
    parser.add_argument("--retrieval", type=Path, default=None, help="检索落盘映射（join 校验）")
    parser.add_argument("--fingerprint", default=None, help="期望的嵌入模型指纹")
    parser.add_argument(
        "--visibility", type=Path, default=None, help="cutoff_visibility.audit_plan 报告"
    )
    parser.add_argument("--contrast", type=Path, default=None, help="contrast_preflight 报告")
    parser.add_argument("--eligibility", type=Path, default=None, help="switch_replay_real 结果")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = run(
        {
            "plan_path": args.plan,
            "arms": [name for name in args.arms.split(",") if name],
            "arm_table": _arm_table(args.arm_table),
            "purpose": args.purpose,
            "registry_path": args.registry,
            "manifest_path": args.manifest,
            "result_path": args.result,
            "qa_path": args.qa,
            "evidence_path": args.evidence,
            "retrieval_path": args.retrieval,
            "fingerprint": args.fingerprint,
            "visibility_path": args.visibility,
            "contrast_path": args.contrast,
            "eligibility_path": args.eligibility,
        }
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "eval precheck written",
        output=str(args.output),
        stop_failures=payload["stop_failures"],
        ok=payload["ok_to_spend_budget"],
    )


if __name__ == "__main__":
    main()
