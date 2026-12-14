"""评测自检的九个单项检查（由 eval_precheck 汇总; 每项返回 status/stop_class/detail/evidence）.

口径全部复用既有实现, 不在本模块重写; 输入缺失如实记 not_applicable。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.coding.budget_arms import ARMS
from benchmarks.coding.budget_contract import BudgetContractError, precheck_arms, raise_if_invalid
from benchmarks.coding.precheck_base import MISSING_INPUT as MISSING_INPUT
from benchmarks.coding.precheck_base import STATUSES as STATUSES
from benchmarks.coding.precheck_base import _check as _check
from benchmarks.coding.precheck_base import _read_json as _read_json
from benchmarks.coding.registry_check import BLIND as BLIND
from benchmarks.coding.registry_check import DEVELOPMENT as DEVELOPMENT
from benchmarks.coding.registry_check import PURPOSES as PURPOSES
from benchmarks.coding.registry_check import check_registry as check_registry
from benchmarks.coding.result_integrity import audit as audit_result
from benchmarks.run_manifest import ManifestError, RunManifest
from benchmarks.vertical.evidence_join import EvidenceJoinError, join_validate, read_evidence

__all__ = [
    "BLIND",
    "DEVELOPMENT",
    "MISSING_INPUT",
    "PURPOSES",
    "STATUSES",
    "_check",
    "_read_json",
    "check_budget",
    "check_contrast",
    "check_eligibility",
    "check_evidence_join",
    "check_fingerprint",
    "check_manifest",
    "check_registry",
    "check_result",
    "check_visibility",
]


def check_budget(
    arms: list[str] | None, *, table: dict[str, tuple[int, int, str, str]] | None = None
) -> dict[str, Any]:
    """预算档位与解题器契约一致; 错配在消耗模型预算前暴露.

    ``table`` 是臂表（缺省为预算消融的 ``budget_arms.ARMS``）; 其他实验传自己的
    臂表, 档位仍走同一份契约 —— 不存在「这个实验不用校验预算」的豁免。
    """
    arms_table = ARMS if table is None else table
    if not arms:
        return _check(
            "budget_contract",
            MISSING_INPUT,
            stop=True,
            detail="未提供 --arms; 用臂表里登记的臂名（逗号分隔）",
            evidence="-",
        )
    try:
        unknown = [name for name in arms if name not in arms_table]
        if unknown:
            raise BudgetContractError(f"unknown arms (not in the arm table): {unknown}")
        raise_if_invalid(precheck_arms(tuple(arms), arms_table))
    except BudgetContractError as exc:
        return _check("budget_contract", "fail", stop=True, detail=str(exc), evidence="--arms")
    return _check(
        "budget_contract",
        "pass",
        stop=True,
        detail=f"{len(arms)} 个臂全部通过契约预检",
        evidence="--arms",
    )


def check_manifest(manifest_path: Path | None) -> dict[str, Any]:
    """运行清单头与逐题行通过字段契约校验."""
    if manifest_path is None or not manifest_path.exists():
        return _check(
            "run_manifest",
            MISSING_INPUT,
            stop=True,
            detail="未提供 --manifest; 先用 RunManifest 落盘运行清单",
            evidence="-",
        )
    try:
        manifest = RunManifest.load(manifest_path)
    except (ManifestError, ValueError, KeyError) as exc:
        return _check(
            "run_manifest", "fail", stop=True, detail=str(exc), evidence=str(manifest_path)
        )
    summary = manifest.summary()
    detail = json.dumps(
        {"summary": summary, "coverage": manifest.field_coverage()}, ensure_ascii=False
    )
    return _check("run_manifest", "pass", stop=True, detail=detail, evidence=str(manifest_path))


def check_result(result: dict[str, Any] | None, result_path: Path | None) -> dict[str, Any]:
    """结果完整性与配对完整性（result_integrity）."""
    if result is None or result_path is None:
        return _check(
            "result_integrity",
            MISSING_INPUT,
            stop=True,
            detail="未提供 --result; 传实验结果文件（含 rows/groups）",
            evidence="-",
        )
    try:
        report = audit_result(result)
    except (KeyError, TypeError, ValueError) as exc:
        return _check(
            "result_integrity", "fail", stop=True, detail=str(exc), evidence=str(result_path)
        )
    status = "pass" if report.get("consistent") else "fail"
    keys = ("rows", "arms_declared_without_rows", "arms_with_rows_without_group")
    detail = json.dumps({key: report[key] for key in keys}, ensure_ascii=False)
    return _check("result_integrity", status, stop=True, detail=detail, evidence=str(result_path))


def check_evidence_join(
    qa_path: Path | None,
    evidence_path: Path | None,
    retrieval_path: Path | None,
    fingerprint: str | None,
) -> dict[str, Any]:
    """证据合表: 重复键、缺题、排名、嵌入指纹四类校验（§2.5）."""
    provided = [path for path in (qa_path, evidence_path, retrieval_path) if path is not None]
    if len(provided) < 3:
        return _check(
            "evidence_join",
            MISSING_INPUT,
            stop=True,
            detail="合表校验需要 --qa/--evidence/--retrieval 三份文件",
            evidence="-",
        )
    try:
        qa_rows = json.loads(qa_path.read_text("utf8")).get("rows", [])  # type: ignore[union-attr]
        evidence = read_evidence(evidence_path)  # type: ignore[arg-type]
        retrieval = json.loads(retrieval_path.read_text("utf8"))  # type: ignore[union-attr]
        report = join_validate(
            qa_rows,
            evidence,
            retrieval,
            arm="hybrid",
            retrieval_arm="hybrid",
            embedding_fingerprint=fingerprint,
        )
    except (EvidenceJoinError, KeyError, ValueError) as exc:
        return _check(
            "evidence_join",
            "fail",
            stop=True,
            detail=str(exc),
            evidence="--qa/--evidence/--retrieval",
        )
    return _check(
        "evidence_join",
        "pass",
        stop=True,
        detail=json.dumps(report, ensure_ascii=False),
        evidence="--qa/--evidence/--retrieval",
    )


def check_visibility(visibility: dict[str, Any] | None) -> dict[str, Any]:
    """截止点可见性: ``future_commit`` 行必须先剔除（§2.2）, 缺失如实计数."""
    if visibility is None:
        return _check(
            "cutoff_visibility",
            MISSING_INPUT,
            stop=True,
            detail="未提供 --visibility; 先用 cutoff_visibility.audit_plan 落盘审计报告",
            evidence="-",
        )
    counts = visibility.get("counts") or {}
    future = int(counts.get("future_commit", 0))
    missing = int(counts.get("missing", 0))
    if future:
        return _check(
            "cutoff_visibility",
            "fail",
            stop=True,
            detail=f"{future} 条检查的解决点在截止点之后, 必须先剔除",
            evidence=str(visibility.get("future_commit_checks", [])[:6]),
        )
    if not int(counts.get("visible", 0)):
        return _check(
            "cutoff_visibility",
            "unknown",
            stop=True,
            detail=f"没有已核实的可见行（missing={missing}）",
            evidence="--visibility",
        )
    detail = f"visible={counts.get('visible')} missing={missing}"
    return _check("cutoff_visibility", "pass", stop=True, detail=detail, evidence="--visibility")


def check_contrast(contrast: dict[str, Any] | None) -> dict[str, Any]:
    """对照有效性: 未形成有效对照时不再值得消耗生成预算（§2.2）."""
    if contrast is None:
        return _check(
            "contrast_preflight",
            MISSING_INPUT,
            stop=True,
            detail="未提供 --contrast; 先跑 contrast_preflight.preflight 并落盘报告",
            evidence="-",
        )
    stopped = bool(contrast.get("stop_expensive_generation"))
    verdict = str(contrast.get("verdict", "unknown"))
    if stopped or verdict == "no_effective_contrast":
        return _check(
            "contrast_preflight",
            "fail",
            stop=True,
            detail=f"verdict={verdict}, 未形成有效对照, 暂停昂贵生成",
            evidence="--contrast",
        )
    return _check(
        "contrast_preflight",
        "pass",
        stop=True,
        detail=f"verdict={verdict}",
        evidence="--contrast",
    )


def check_eligibility(eligibility: dict[str, Any] | None) -> dict[str, Any]:
    """可触发先验（§2.2）: 报各开关的 n_eligible; 全零时没有对照可言."""
    if eligibility is None:
        return _check(
            "switch_eligibility",
            MISSING_INPUT,
            stop=False,
            detail="未提供 --eligibility; 可选传 switch_replay_real 的结果文件",
            evidence="-",
        )
    switches = eligibility.get("switches") or {}
    counts = {
        name: int((row.get("contrast") or {}).get("n_eligible", 0) or 0)
        for name, row in switches.items()
    }
    if counts and all(value == 0 for value in counts.values()):
        return _check(
            "switch_eligibility",
            "unknown",
            stop=False,
            detail=f"全部开关可触发数为 0, 检索侧对照无从谈起: {counts}",
            evidence="--eligibility",
        )
    return _check(
        "switch_eligibility",
        "pass",
        stop=False,
        detail=json.dumps(counts),
        evidence="--eligibility",
    )


def check_fingerprint(result: dict[str, Any] | None, expected: str | None) -> dict[str, Any]:
    """嵌入模型指纹与冻结清单一致（§25 的另一半）: 换模型就是新运行."""
    if result is None or not expected:
        return _check(
            "embedding_fingerprint",
            MISSING_INPUT,
            stop=True,
            detail="同时提供 --result 与 --fingerprint 才能核对",
            evidence="-",
        )
    actual = ((result.get("run_metadata") or {}).get("embedder") or {}).get("fingerprint")
    if not actual:
        return _check(
            "embedding_fingerprint",
            "unknown",
            stop=True,
            detail="结果文件没有 run_metadata.embedder.fingerprint, 无法核对",
            evidence="--result",
        )
    if actual != expected:
        return _check(
            "embedding_fingerprint",
            "fail",
            stop=True,
            detail=f"指纹不一致: 结果 {actual} vs 期望 {expected}（换模型必须开新运行）",
            evidence="--result/--fingerprint",
        )
    detail = f"fingerprint={actual}"
    return _check("embedding_fingerprint", "pass", stop=True, detail=detail, evidence="--result")
