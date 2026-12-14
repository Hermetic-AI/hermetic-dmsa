"""四子项净增的配对与逐题聚合：把两臂回执折成救回 / 带坏 / 无变化。

拆分原因：报表组装 + 配对聚合合在一个文件会超过 300 行硬规范。本模块只做纯计算：
按（题、噪声、重复）配对两臂回执，逐题逐指标给结论，再按四子项小计；不读文件、
不写文件、不做任何生成或判分。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from benchmarks.coding.budget_paired import pair_key
from dmsa.errors import DMSAError

SLICES = ("bug/relevant", "bug/noisy", "feature/relevant", "feature/noisy")
METRICS = ("pass", "first_complete", "applicable")
PRIMARY_METRIC = "pass"
ROW_FIELDS = ("project", "task", "noise", "repeat", "arm", "pass", "first_complete", "edit_status")
KINDS = {"bug", "feature"}


def validate_rows(rows: list[dict[str, Any]], source: str) -> None:
    """确认回执行字段齐全；缺字段抛出 DMSAError 而不是 KeyError。"""
    for index, row in enumerate(rows):
        missing = [field for field in ROW_FIELDS if field not in row]
        if missing:
            raise DMSAError(f"receipt row {index} in {source} missing fields: {missing}")


def metric_value(row: dict[str, Any], metric: str) -> int:
    """取一行在某指标下的 0/1 取值；applicable 由 edit_status 推出。"""
    if metric == "applicable":
        return int(row["edit_status"] == "edited")
    return int(bool(row[metric]))


def outcome_label(delta: int) -> str:
    """把单个配对键的 delta 折成救回 / 带坏 / 无变化。"""
    return "rescued" if delta > 0 else ("harmed" if delta < 0 else "unchanged")


def verdict_label(net: int) -> str:
    """把题级净 delta 折成三档结论：正=improved，负=worsened，零=unchanged。"""
    return "improved" if net > 0 else ("worsened" if net < 0 else "unchanged")


def question_block(
    keys: list[tuple[str, str, str, int]],
    left: dict[Any, dict[str, Any]],
    right: dict[Any, dict[str, Any]],
    kind: str,
) -> dict[str, Any]:
    """一道题（同一噪声下跨重复）的逐指标净增与逐重复明细。"""
    counts = {metric: Counter() for metric in METRICS}
    repeats = []
    for key in sorted(keys):
        outcomes = {}
        for metric in METRICS:
            delta = metric_value(right[key], metric) - metric_value(left[key], metric)
            label = outcome_label(delta)
            outcomes[metric] = label
            counts[metric][label] += 1
        repeats.append({"repeat": key[3], **outcomes})
    metrics = {}
    for metric in METRICS:
        net = int(counts[metric]["rescued"]) - int(counts[metric]["harmed"])
        metrics[metric] = {
            "rescued": int(counts[metric]["rescued"]),
            "harmed": int(counts[metric]["harmed"]),
            "unchanged": int(counts[metric]["unchanged"]),
            "net": net,
            "verdict": verdict_label(net),
        }
    project, task, noise, _ = keys[0]
    return {
        "project": project,
        "task": task,
        "task_prefix": task[:7],
        "kind": kind,
        "noise": noise,
        "slice": f"{kind}/{noise}",
        "verdict": metrics[PRIMARY_METRIC]["verdict"],
        "metrics": metrics,
        "repeats": repeats,
    }


def slice_block(questions: list[dict[str, Any]]) -> dict[str, Any]:
    """一个子项的小计：题数、配对数与逐指标救回 / 带坏 / 无变化。"""
    metrics = {}
    for metric in METRICS:
        rescued = sum(q["metrics"][metric]["rescued"] for q in questions)
        harmed = sum(q["metrics"][metric]["harmed"] for q in questions)
        unchanged = sum(q["metrics"][metric]["unchanged"] for q in questions)
        verdicts = Counter(q["metrics"][metric]["verdict"] for q in questions)
        metrics[metric] = {
            "rescued": rescued,
            "harmed": harmed,
            "unchanged": unchanged,
            "net_pairs": rescued - harmed,
            "improved": int(verdicts["improved"]),
            "worsened": int(verdicts["worsened"]),
            "unchanged_questions": int(verdicts["unchanged"]),
            "net_questions": int(verdicts["improved"]) - int(verdicts["worsened"]),
        }
    primary = metrics[PRIMARY_METRIC]
    return {
        "n_questions": len(questions),
        "n_pairs": primary["rescued"] + primary["harmed"] + primary["unchanged"],
        "metrics": metrics,
        "questions": sorted(questions, key=lambda q: (q["project"], q["task_prefix"])),
    }


def pair_contrast(
    rows: list[dict[str, Any]],
    baseline: str,
    arm: str,
    kind_map: dict[tuple[str, str], str],
    *,
    input_file: str = "",
    role: str = "candidate",
) -> dict[str, Any]:
    """把一个结果文件里的两臂按（题、噪声、重复）配对，给出四子项逐题净增。

    臂缺失或没有共同配对键时不硬造数字，返回带 ``unavailable_reason`` 的块。
    """
    validate_rows(rows, input_file or "<rows>")
    present = {str(row["arm"]) for row in rows}
    missing = [name for name in (baseline, arm) if name not in present]
    head = {"input_file": input_file, "baseline": baseline, "arm": arm, "role": role}
    if missing:
        return {**head, "unavailable_reason": f"missing arms in receipts: {missing}"}
    left = {pair_key(row): row for row in rows if row["arm"] == baseline}
    right = {pair_key(row): row for row in rows if row["arm"] == arm}
    keys = sorted(set(left) & set(right))
    if not keys:
        return {**head, "unavailable_reason": "no paired keys between the two arms"}
    grouped: dict[str, dict[str, list[Any]]] = {}
    unmapped = []
    for key in keys:
        project, task, noise, _ = key
        kind = str(left[key].get("kind") or kind_map.get((project, task[:7]), ""))
        if kind not in KINDS:
            unmapped.append({"project": project, "task": task, "noise": noise, "repeat": key[3]})
            continue
        cell = grouped.setdefault(f"{kind}/{noise}", {}).setdefault(f"{project}/{task}", [])
        cell.append(key)
    slices = {}
    for name in SLICES:
        questions = [
            question_block(keys_of_question, left, right, name.split("/")[0])
            for keys_of_question in grouped.get(name, {}).values()
        ]
        slices[name] = slice_block(questions)
    return {
        **head,
        "paired_keys": len(keys),
        "unmatched": {
            "baseline_only": [list(key) for key in sorted(set(left) - set(right))],
            "arm_only": [list(key) for key in sorted(set(right) - set(left))],
        },
        "slices": slices,
        "totals": {
            metric: {
                label: sum(slices[name]["metrics"][metric][label] for name in SLICES)
                for label in (
                    "rescued",
                    "harmed",
                    "unchanged",
                    "net_pairs",
                    "improved",
                    "worsened",
                    "unchanged_questions",
                    "net_questions",
                )
            }
            for metric in METRICS
        },
        "unmapped_questions": unmapped,
    }
