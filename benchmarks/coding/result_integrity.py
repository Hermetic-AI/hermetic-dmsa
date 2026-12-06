"""结果文件完整性：groups/rows 一致性、臂别名与模型/flush 溯源。

为什么需要它：``public-frozen-fresh.json`` 的 ``groups`` 声明 9 个臂共 132 次执行，而 ``rows`` 只有
124 行且没有 ``first256``；1205 的诊断文件只记 ``model_name``，不记模型指纹与 flush 策略。本模块提供
三件事：只读审计、用可验证的方式补齐别名行、追加溯源字段。

补行纪律：别名行必须是源臂对应 item 的逐字副本（只改 ``arm`` 字段），并且补完后由这些行重算的统计
必须与 ``groups`` 里该臂的声明逐字段一致；任何一项对不上就拒绝写入，绝不凭空造行。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
DERIVABLE = ("executions", "first_json", "final_json", "applicable", "passed")
EXTRA = ("visible_changed", "source_changed")


def load(path: Path) -> dict[str, Any]:
    """读一份结果文件。"""
    data: dict[str, Any] = json.loads(path.read_text("utf8"))
    return data


def row_key(row: dict[str, Any]) -> tuple[str, str, str]:
    """行的配对键：项目、任务、噪声。"""
    return (str(row["repo"]), str(row["task"]), str(row["noise"]))


def factorial_keys(data: dict[str, Any]) -> set[tuple[str, str, str]]:
    """取 plan 里标记为 factorial 的 item 键。"""
    return {
        (str(item["project"]), str(item["task"]), str(item["noise"]))
        for item in data.get("plan", [])
        if item.get("factorial")
    }


def derived_stats(rows: list[dict[str, Any]]) -> dict[str, int]:
    """由行重算 groups 能声明的字段；行里没有的字段不猜。"""
    return {
        "executions": len(rows),
        "first_json": sum(1 for r in rows if r.get("first_complete")),
        "final_json": sum(1 for r in rows if r.get("final_complete")),
        "applicable": sum(1 for r in rows if r.get("edit_status") == "edited"),
        "passed": sum(1 for r in rows if r.get("pass")),
        "visible_changed": sum(1 for r in rows if r.get("visible_changed")),
        "source_changed": sum(1 for r in rows if r.get("source_changed")),
    }


def audit(data: dict[str, Any]) -> dict[str, Any]:
    """只读审计：groups 与 rows 是否一致、每个臂能否由行重算。"""
    rows = data.get("rows", [])
    groups = data.get("groups", {})
    arms_rows = {str(r["arm"]) for r in rows}
    arms_groups = set(groups)
    per_arm = {}
    for arm in sorted(arms_groups | arms_rows):
        subset = [r for r in rows if str(r["arm"]) == arm]
        declared = groups.get(arm)
        derived = derived_stats(subset)
        mismatches = {}
        if declared:
            for field in DERIVABLE + EXTRA:
                if field in declared and declared[field] != derived[field]:
                    mismatches[field] = {"declared": declared[field], "derived": derived[field]}
        per_arm[arm] = {
            "rows": len(subset),
            "declared_executions": declared.get("executions") if declared else None,
            "derived": derived,
            "mismatches": mismatches,
        }
    return {
        "rows": len(rows),
        "group_executions_total": sum(int(g.get("executions", 0)) for g in groups.values()),
        "arms_in_groups": sorted(arms_groups),
        "arms_in_rows": sorted(arms_rows),
        "arms_declared_without_rows": sorted(arms_groups - arms_rows),
        "arms_with_rows_without_group": sorted(arms_rows - arms_groups),
        "per_arm": per_arm,
        "consistent": not (arms_groups - arms_rows) and not (arms_rows - arms_groups),
    }


def alias_rows(
    data: dict[str, Any], alias: str, source: str, keys: set[tuple[str, str, str]]
) -> list[dict[str, Any]]:
    """把源臂在给定 item 集合上的行逐字复制成别名行，只改 arm 字段。"""
    picked = [r for r in data.get("rows", []) if str(r["arm"]) == source and row_key(r) in keys]
    if len(picked) != len(keys):
        raise DMSAError(
            f"source arm {source} has {len(picked)} rows for {len(keys)} keys; refusing to alias"
        )
    return [{**row, "arm": alias} for row in picked]


def repair(data: dict[str, Any], alias: str = "first256", source: str = "fixed") -> dict[str, Any]:
    """补齐别名行并写入 arm_aliases；重算统计与 groups 不一致时拒绝。"""
    if alias in {str(r["arm"]) for r in data.get("rows", [])}:
        raise DMSAError(f"arm {alias} already has rows; nothing to repair")
    if alias not in data.get("groups", {}):
        raise DMSAError(f"arm {alias} is not declared in groups; refusing to invent it")
    keys = factorial_keys(data)
    added = alias_rows(data, alias, source, keys)
    declared = data["groups"][alias]
    derived = derived_stats(added)
    mismatches = {
        field: {"declared": declared[field], "derived": derived[field]}
        for field in DERIVABLE + EXTRA
        if field in declared and declared[field] != derived[field]
    }
    if mismatches:
        raise DMSAError(f"alias rows do not reproduce declared group stats: {mismatches}")
    out = dict(data)
    out["rows"] = list(data.get("rows", [])) + added
    out["arm_aliases"] = {
        alias: {
            "source_arm": source,
            "keys": [list(k) for k in sorted(keys)],
            "note": (
                "这些行是源臂在 factorial 子集上的逐字副本（只改 arm 字段），不是独立执行；"
                "按行聚合时必须按 arm 分组，不能把总行数当成独立执行次数。"
            ),
        }
    }
    LOG.info("alias rows added", alias=alias, source=source, rows=len(added))
    return out


def provenance(
    data: dict[str, Any], source: Path | None, *, ran_model: bool = True
) -> dict[str, Any]:
    """按 source_results 推出模型指纹；flush 无记录时如实写 null。

    ``ran_model=False`` 用于纯解析 / 纯 SQL 的诊断文件：它们不调用模型，指纹与 flush 都不适用，
    必须写 null 而不是从别处借一个指纹。
    """
    if not ran_model:
        return {
            "model_digest": None,
            "model_digest_source": None,
            "flush": None,
            "flush_note": "该文件不运行模型，模型指纹与 flush 都不适用",
        }
    digest = None
    origin = None
    if source is not None and source.exists():
        digest = load(source).get("model")
        origin = str(source)
    return {
        "model_digest": digest,
        "model_digest_source": origin,
        "flush": data.get("flush"),
        "flush_note": (
            "源结果文件没有 flush 字段，无法从落盘数据判定当时的生成协议"
            if data.get("flush") is None
            else "沿用源结果文件记录的 flush"
        ),
    }


def main() -> None:
    """按命令行审计或修复一份结果文件，并把审计报告写进单独的新文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--repair-alias", default=None)
    parser.add_argument("--alias-source", default="fixed")
    parser.add_argument("--add-provenance", type=Path, default=None)
    parser.add_argument("--no-model", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()
    data = load(args.target.resolve())
    report: dict[str, Any] = {"target": str(args.target), "audit_before": audit(data)}
    if args.repair_alias:
        data = repair(data, args.repair_alias, args.alias_source)
        report["audit_after"] = audit(data)
    if args.add_provenance is not None or args.no_model:
        source = args.add_provenance.resolve() if args.add_provenance else None
        block = provenance(data, source, ran_model=not args.no_model)
        data = {
            **data,
            "model_digest": block["model_digest"],
            "flush": block["flush"],
            "provenance": block,
        }
        report["provenance"] = block
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    report["written"] = str(args.output)
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    LOG.info("integrity report ready", target=str(args.target), written=str(args.output))


if __name__ == "__main__":
    main()
