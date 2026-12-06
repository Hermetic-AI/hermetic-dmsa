"""把 pass 从单次生成的结果改成多数票，并用实测噪声底给出区间。

为什么不能靠重复生成：实测同一 ``(题, 噪声, 臂)`` 的两个 repeat 在 88 个键上提示指纹、回答哈希与
``pass`` 全部相同（``temperature 0`` + ``seed 42`` + deep flush 下生成是确定的），所以对 repeat 做
多数票是空操作——本模块会如实报告 ``vote_informative``。有信息量的投票只能跨**语义中性的提示
变体**，也就是噪声底本身测的那三个空白扰动；跨不同处理的臂投票是错的，因此变体集合必须由调用方
用 ``--arms`` 显式声明。

区间口径：把噪声底实测的单行翻转率当作每行的不稳定概率 ``p``，臂级多数票通过率的区间取
``rate ± 1.96 * sqrt(p * (1 - p) / n)``。这是把噪声底当置信区间的直接实现；它假设各行独立，
该假设未验证，因此区间只用于阻止把微小的 ``pass`` 差异当成信号。
"""

from __future__ import annotations

import argparse
import json
from math import sqrt
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
Z = 1.96


def load_rows(experiment: Path) -> list[dict[str, Any]]:
    """读实验目录里的全部回执。"""
    root = experiment / "receipts"
    if not root.exists():
        raise DMSAError(f"{experiment} has no receipts directory")
    return [json.loads(p.read_text("utf8")) for p in sorted(root.rglob("*.json"))]


def group_by_repeat(
    rows: list[dict[str, Any]],
) -> dict[tuple[str, str, str, str], list[dict[str, Any]]]:
    """按 (项目, 任务, 噪声, 臂) 聚合，组内是同一处理的多次重复。"""
    out: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        key = (str(row["project"]), str(row["task"])[:7], str(row["noise"]), str(row["arm"]))
        out.setdefault(key, []).append(row)
    return out


def group_by_variant(
    rows: list[dict[str, Any]], arms: list[str]
) -> dict[tuple[str, str, str], list[dict[str, Any]]]:
    """按 (项目, 任务, 噪声) 聚合，组内是调用方声明的语义中性变体。"""
    if len(arms) < 2:
        raise DMSAError("variant vote needs at least two arms")
    out: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if str(row["arm"]) not in arms:
            continue
        key = (str(row["project"]), str(row["task"])[:7], str(row["noise"]))
        out.setdefault(key, []).append(row)
    return {k: v for k, v in out.items() if len({str(r["arm"]) for r in v}) >= 2}


def vote(passes: list[bool]) -> dict[str, Any]:
    """多数票；平票时弃权而不是随便挑一个。"""
    if not passes:
        raise DMSAError("cannot vote on an empty list")
    yes = sum(1 for p in passes if p)
    no = len(passes) - yes
    if yes == no:
        return {"votes": len(passes), "yes": yes, "no": no, "majority": None, "unanimous": False}
    return {
        "votes": len(passes),
        "yes": yes,
        "no": no,
        "majority": yes > no,
        "unanimous": yes in (0, len(passes)),
    }


def noise_floor(path: Path) -> dict[str, Any]:
    """从提示微扰对照里读实测翻转率。"""
    data = json.loads(path.read_text("utf8"))
    paired = 0
    changed = 0
    for comp in data.get("comparisons", []):
        paired += int(comp.get("paired_keys", 0))
        changed += len(comp.get("pass_changed", []))
    if paired == 0:
        raise DMSAError(f"{path} has no paired keys")
    return {"paired_keys": paired, "pass_changed": changed, "flip_rate": changed / paired}


def interval(rate: float, rows: int, flip_rate: float) -> dict[str, float]:
    """把噪声底翻转率当每行不稳定概率，给出臂级多数票通过率的区间。"""
    if rows <= 0:
        raise DMSAError("interval needs at least one row")
    half = Z * sqrt(flip_rate * (1.0 - flip_rate) / rows)
    return {
        "rate": rate,
        "half_width": half,
        "lower": max(0.0, rate - half),
        "upper": min(1.0, rate + half),
    }


def summarize(groups: dict[Any, list[dict[str, Any]]], flip_rate: float) -> dict[str, Any]:
    """逐组投票并汇总；分歧组数决定这次投票是否有信息量。"""
    per_group = []
    for key, items in sorted(groups.items()):
        passes = [bool(r.get("pass")) for r in items]
        result = vote(passes)
        per_group.append({"key": list(key), "arms": [str(r["arm"]) for r in items], **result})
    rows = len(per_group)
    majority_yes = sum(1 for g in per_group if g["majority"] is True)
    ties = sum(1 for g in per_group if g["majority"] is None)
    split = sum(1 for g in per_group if not g["unanimous"])
    rate = majority_yes / rows if rows else 0.0
    return {
        "groups": rows,
        "majority_passed": majority_yes,
        "ties": ties,
        "split_groups": split,
        "vote_informative": split > 0,
        "majority_rate": rate,
        "interval": interval(rate, rows, flip_rate) if rows else None,
        "per_group": per_group,
    }


def run(
    output: Path,
    experiment: Path,
    mode: str,
    arms: list[str],
    floor_path: Path,
) -> dict[str, Any]:
    """按模式投票并写出结果文件。"""
    rows = load_rows(experiment)
    floor = noise_floor(floor_path)
    groups: dict[Any, list[dict[str, Any]]]
    if mode == "repeat":
        groups = group_by_repeat(rows)
    elif mode == "variant":
        groups = group_by_variant(rows, arms)
    else:
        raise DMSAError(f"unknown mode: {mode}")
    summary = summarize(groups, floor["flip_rate"])
    payload = {
        "purpose": "把 pass 改成多数票，并用实测噪声底给出区间",
        "mode": mode,
        "experiment": str(experiment),
        "declared_arms": arms,
        "noise_floor": floor,
        "summary": summary,
        "caveats": (
            "重复生成在当前协议下是确定的（88 个键的两次 repeat 提示指纹、回答哈希与 pass 全部"
            "相同），因此 repeat 模式的投票没有信息量；variant 模式只允许跨调用方显式声明的"
            "语义中性变体。区间假设各行独立，该假设未验证。"
        ),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    LOG.info("pass vote written", output=str(output), mode=mode, groups=summary["groups"])
    return payload


def main() -> None:
    """按命令行做 repeat 或 variant 投票。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--mode", choices=("repeat", "variant"), required=True)
    parser.add_argument("--arms", default="")
    parser.add_argument("--noise-floor", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    arms = [name for name in args.arms.split(",") if name]
    run(
        args.output.resolve(),
        args.experiment.resolve(),
        args.mode,
        arms,
        args.noise_floor.resolve(),
    )


if __name__ == "__main__":
    main()
