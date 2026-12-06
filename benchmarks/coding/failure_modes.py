"""把主指标从 pass 换成失败模式分布。

为什么换：``pass`` 在当前样本量下不可用——噪声底实测 48 行里 ``pass`` 翻转 8 次，且 8 次全部落在
同一个项目的 4 条通过行上；``base`` 与 ``base_window`` 16/16 逐项全等说明这不是会话噪声，而是提示
字节序列的确定性函数。失败模式分布是机制级指标：它回答「模型卡在哪一步」，不受单次生成翻转影响。

分类只依据实测出现过的错误字符串前缀，不做语义猜测；任何没见过的字符串都进 ``other`` 并原样保留
前缀，不允许吞掉。已知前缀（跨 1205 冻结回放与 1206 消融回执实测）：
``incomplete JSON or malformed edit``、``unknown file or invalid inclusive range``、
``range outside shown lines or invalid replacement``、``Python syntax``、``overlapping edits``、
``generation response lacks usage statistics``。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
PREFIXES: tuple[tuple[str, str], ...] = (
    ("incomplete JSON or malformed edit", "malformed_json"),
    ("unknown file or invalid inclusive range", "unknown_file_or_range"),
    ("range outside shown lines", "outside_shown_lines"),
    ("Python syntax", "python_syntax"),
    ("overlapping edits", "overlapping_edits"),
    ("generation response lacks usage statistics", "generation_payload"),
)
MODES = (*(mode for _, mode in PREFIXES), "applied", "other")


def classify(error: str, status: str | None = None) -> str:
    """把一条错误字符串归到失败模式；空错误且已应用记 applied，未知前缀记 other。"""
    if status == "incomplete_generation":
        return "generation_payload"
    text = (error or "").strip()
    if not text:
        return "applied"
    for prefix, mode in PREFIXES:
        if text.startswith(prefix):
            return mode
    return "other"


def other_prefixes(rows: list[dict[str, Any]]) -> dict[str, int]:
    """列出落进 other 的原始前缀，确保没有被悄悄吞掉的失败原因。"""
    counter: dict[str, int] = {}
    for row in rows:
        for field in ("initial_error", "final_error"):
            text = str(row.get(field) or "").strip()
            if text and classify(text, row.get("status")) == "other":
                key = text.split(":")[0][:60]
                counter[key] = counter.get(key, 0) + 1
    return dict(sorted(counter.items(), key=lambda kv: -kv[1]))


def classify_row(row: dict[str, Any]) -> dict[str, Any]:
    """一行回执的失败模式：首轮模式、最终模式，以及应用后的判分结果。"""
    status = row.get("status")
    applied = str(row.get("edit_status")) == "edited"
    return {
        "arm": row.get("arm"),
        "first_mode": classify(str(row.get("initial_error") or ""), status),
        "final_mode": classify(str(row.get("final_error") or ""), status),
        "applied": applied,
        "passed": bool(row.get("pass")),
        "unscorable": bool(row.get("unscorable")),
        "first_complete": bool(row.get("first_complete")),
    }


def distribute(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """按臂给出失败模式分布；计数与占比都给，占比分母是该臂行数。"""
    by_arm: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = classify_row(row)
        arm = str(item["arm"])
        bucket = by_arm.setdefault(
            arm, {"rows": 0, "first": {}, "final": {}, "applied": 0, "passed": 0}
        )
        bucket["rows"] += 1
        bucket["first"][item["first_mode"]] = bucket["first"].get(item["first_mode"], 0) + 1
        bucket["final"][item["final_mode"]] = bucket["final"].get(item["final_mode"], 0) + 1
        bucket["applied"] += int(item["applied"])
        bucket["passed"] += int(item["passed"])
        bucket["unscorable"] = bucket.get("unscorable", 0) + int(item["unscorable"])
    for bucket in by_arm.values():
        total = bucket["rows"] or 1
        bucket["first_rate"] = {k: round(v / total, 4) for k, v in sorted(bucket["first"].items())}
        bucket["final_rate"] = {k: round(v / total, 4) for k, v in sorted(bucket["final"].items())}
    return by_arm


def rows_from_result(path: Path) -> list[dict[str, Any]]:
    """从结果文件的 rows 读回执。"""
    data = json.loads(path.read_text("utf8"))
    rows = data.get("rows")
    if not isinstance(rows, list):
        raise DMSAError(f"{path} has no rows list")
    return rows


def rows_from_experiment(path: Path) -> list[dict[str, Any]]:
    """从实验目录的 receipts 读回执。"""
    root = path / "receipts"
    if not root.exists():
        raise DMSAError(f"{path} has no receipts directory")
    return [json.loads(p.read_text("utf8")) for p in sorted(root.rglob("*.json"))]


def run(output: Path, rows: list[dict[str, Any]], source: str) -> dict[str, Any]:
    """写出失败模式分布；pass 只作为附属字段保留，不再是主指标。"""
    payload = {
        "purpose": "把主指标从 pass 换成失败模式分布",
        "source": source,
        "rows": len(rows),
        "modes": list(MODES),
        "by_arm": distribute(rows),
        "other_prefixes": other_prefixes(rows),
        "caveats": (
            "pass 在当前样本量下不可用（噪声底 48 行里翻转 8 次且集中在同一项目的 4 条通过行）；"
            "本文件把 pass 降为附属字段，主指标是首轮与最终失败模式分布。"
        ),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    LOG.info("failure mode distribution written", output=str(output), rows=len(rows))
    return payload


def main() -> None:
    """按命令行从结果文件或实验目录生成失败模式分布。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, default=None)
    parser.add_argument("--experiment", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (args.result is None) == (args.experiment is None):
        raise DMSAError("give exactly one of --result or --experiment")
    if args.result is not None:
        rows = rows_from_result(args.result.resolve())
        source = str(args.result)
    else:
        rows = rows_from_experiment(args.experiment.resolve())
        source = str(args.experiment)
    run(args.output.resolve(), rows, source)


if __name__ == "__main__":
    main()
