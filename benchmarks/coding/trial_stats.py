"""配对试验的统计与样本量工具（goal 提示词 P0-D; 方案 §5.4 的统计细则）.

``gradient/release.py`` 的 ``_lower`` 已有按仓库再按任务两级成组抽样的单侧下界;
本模块补齐其余细则, 口径与之一致（delta = 候选通过 − 基线通过, 同题同条件成组）:
双侧 95% 区间（两级成组重抽样百分位）; 逐仓结果与去一仓方向（少数仓时区间只作
诊断, 方向翻转单独暴露）; 按真实流量加权（缺仓权重显式报错, 不静默当 0）; 样本量
正态近似 ``n = (z_{1-α/2}+z_{power})² · p_disagree / effect²``（总体方案 §5.4 例子:
5pp 提升、20% 不一致 → 约 628 个独立任务）; 整仓校正按设计效应 ``1+(m-1)ρ`` 放大
再折算仓数。

输入两种: 臂级回执文件（``--baseline-arm/--candidate-arm`` 按 (project, task,
noise, repeat) 自联成配对行）或已配对行文件（每行 ``repo``/``task`` +
``baseline_pass``/``candidate_pass`` 或两个 exit 码）。全部数字是本地代理指标,
``official_score`` 恒为 null; 统计只回答「区间多宽、要多少题」, 不解释因果。
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

BOOTSTRAP_ITERATIONS = 2000
SEED = 42


def _delta(row: dict[str, Any]) -> int:
    """一对试验的翻转: 候选通过记 1, 基线通过记 -1, 同对同错记 0."""
    candidate = int(row["candidate_pass"])
    baseline = int(row["baseline_pass"])
    return candidate - baseline


def load_paired_rows(
    path: Path,
    *,
    baseline_arm: str | None = None,
    candidate_arm: str | None = None,
) -> list[dict[str, Any]]:
    """从结果文件读配对行.

    臂级回执（给 ``--baseline-arm/--candidate-arm``）按 (project, task, noise,
    repeat) 自联, 每行取 ``pass`` 布尔; 已配对行文件直接读 ``repo``/``task``/
    ``baseline_pass``/``candidate_pass``（或 ``baseline_exit``/``candidate_exit``,
    退出码 0 记通过）。键冲突或一半缺臂时拒绝, 不静默丢行。
    """
    data = json.loads(path.read_text("utf8"))
    rows = data.get("rows")
    if not isinstance(rows, list):
        raise DMSAError(f"{path.name} has no rows list")
    if baseline_arm is None and candidate_arm is None:
        paired: list[dict[str, Any]] = []
        for row in rows:
            if "candidate_pass" in row and "baseline_pass" in row:
                candidate, baseline = row["candidate_pass"], row["baseline_pass"]
            else:
                candidate = int(row["candidate_exit"] == 0)
                baseline = int(row["baseline_exit"] == 0)
            paired.append(
                {
                    "repo": str(row["repo"]),
                    "task": str(row["task"]),
                    "candidate_pass": int(bool(candidate)),
                    "baseline_pass": int(bool(baseline)),
                }
            )
        return paired
    if not baseline_arm or not candidate_arm:
        raise DMSAError("give both --baseline-arm and --candidate-arm, or neither")
    by_key: dict[tuple[str, ...], dict[str, Any]] = {}
    for row in rows:
        arm = str(row.get("arm"))
        if arm not in (baseline_arm, candidate_arm):
            continue
        key = tuple(str(row.get(field)) for field in ("project", "task", "noise", "repeat"))
        slot = "baseline_pass" if arm == baseline_arm else "candidate_pass"
        if key in by_key and slot in by_key[key]:
            raise DMSAError(f"duplicate row for pairing key {key} arm {arm}")
        entry = by_key.setdefault(key, {})
        entry[slot] = int(bool(row.get("pass")))
    paired = []
    for key, entry in sorted(by_key.items()):
        if "baseline_pass" not in entry or "candidate_pass" not in entry:
            raise DMSAError(f"pairing key {key} missing one arm: {sorted(entry)}")
        paired.append({"repo": key[0], "task": key[1], **entry})
    return paired


def _grouped(rows: list[dict[str, Any]]) -> dict[str, dict[str, list[int]]]:
    """按仓再按任务成组; 同一任务的两种条件与重复种子始终同组."""
    groups: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        groups[row["repo"]][row["task"]].append(_delta(row))
    return groups


def paired_bootstrap(
    rows: list[dict[str, Any]], *, iterations: int = BOOTSTRAP_ITERATIONS, seed: int = SEED
) -> dict[str, Any]:
    """两级成组重抽样的双侧 95% 区间与整体均值."""
    groups = _grouped(rows)
    if len(groups) < 2 or sum(len(g) for g in groups.values()) < 4:
        raise DMSAError(
            "need at least 2 repos and 4 pairs for a grouped bootstrap; "
            "少数仓时区间只作诊断, 请先扩样"
        )
    repos = [[statistics.fmean(task) for task in g.values()] for g in groups.values()]
    rng = random.Random(seed)
    samples = sorted(
        statistics.mean(
            statistics.mean(rng.choices(tasks, k=len(tasks)))
            for tasks in rng.choices(repos, k=len(repos))
        )
        for _ in range(iterations)
    )
    mean = statistics.fmean(delta for row in rows for delta in [_delta(row)])
    index_low = max(0, int(0.025 * iterations) - 1)
    index_high = min(iterations - 1, int(0.975 * iterations))
    return {
        "mean": round(mean, 4),
        "ci95_low": round(samples[index_low], 4),
        "ci95_high": round(samples[index_high], 4),
        "n_pairs": len(rows),
        "n_repos": len(groups),
        "iterations": iterations,
        "seed": seed,
    }


def per_repo(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """逐仓结果: 配对数、各自通过数与均值_delta."""
    groups = _grouped(rows)
    report = []
    for repo in sorted(groups):
        deltas = [delta for task in groups[repo].values() for delta in task]
        pairs = [row for row in rows if row["repo"] == repo]
        report.append(
            {
                "repo": repo,
                "n_pairs": len(deltas),
                "baseline_passes": sum(int(row["baseline_pass"]) for row in pairs),
                "candidate_passes": sum(int(row["candidate_pass"]) for row in pairs),
                "mean_delta": round(statistics.fmean(deltas), 4),
            }
        )
    return report


def leave_one_repo_out(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """逐个去掉一仓后的均值方向; 与全量方向相反的行单独标出."""
    full = statistics.fmean(_delta(row) for row in rows)
    report = []
    for repo in sorted({row["repo"] for row in rows}):
        subset = [row for row in rows if row["repo"] != repo]
        if not subset:
            continue
        mean = statistics.fmean(_delta(row) for row in subset)
        report.append(
            {
                "excluded_repo": repo,
                "mean_delta_without": round(mean, 4),
                "direction_flips": (mean > 0) != (full > 0),
            }
        )
    return report


def traffic_weighted_mean(
    rows: list[dict[str, Any]], weights: dict[str, float]
) -> dict[str, Any]:
    """按真实流量加权: 各仓先求均值, 再按权重归一加权; 未覆盖的仓报错."""
    groups = _grouped(rows)
    missing = sorted(set(groups) - set(weights))
    if missing:
        raise DMSAError(f"missing traffic weights for repos: {missing}")
    repos = sorted(groups)
    weighted = sum(float(weights[repo]) * statistics.fmean(
        delta for task in groups[repo].values() for delta in task
    ) for repo in repos)
    total = sum(float(weights[repo]) for repo in repos)
    if total <= 0:
        raise DMSAError("traffic weights must sum to a positive number")
    return {
        "weighted_mean_delta": round(weighted / total, 4),
        "weights": {repo: float(weights[repo]) for repo in repos},
        "unweighted_mean_delta": round(statistics.fmean(_delta(row) for row in rows), 4),
    }


def sample_size(
    disagreement_rate: float,
    effect: float,
    *,
    alpha: float = 0.05,
    power: float = 0.8,
) -> int:
    """配对差的正态近似样本量; 总体方案 §5.4 例子的口径."""
    from statistics import NormalDist

    for name, value in (("disagreement_rate", disagreement_rate), ("effect", effect)):
        if not 0 < value < 1:
            raise DMSAError(f"{name} must be in (0, 1), got {value}")
    z_alpha = NormalDist().inv_cdf(1 - alpha / 2)
    z_power = NormalDist().inv_cdf(power)
    return math.ceil((z_alpha + z_power) ** 2 * disagreement_rate / effect**2)


def required_counts(
    tasks_per_repo: int,
    disagreement_rate: float,
    effect: float,
    intra_repo_correlation: float,
    *,
    alpha: float = 0.05,
    power: float = 0.8,
) -> dict[str, int]:
    """整仓校正的任务量与仓数: 设计效应 ``1+(m-1)ρ`` 放大独立任务量."""
    if tasks_per_repo < 1 or not 0 <= intra_repo_correlation < 1:
        raise DMSAError("tasks_per_repo >= 1 and correlation in [0, 1) required")
    independent = sample_size(disagreement_rate, effect, alpha=alpha, power=power)
    design_effect = 1 + (tasks_per_repo - 1) * intra_repo_correlation
    inflated = math.ceil(independent * design_effect)
    return {
        "independent_tasks": independent,
        "design_effect": round(design_effect, 4),
        "required_tasks": inflated,
        "required_repos": math.ceil(inflated / tasks_per_repo),
        "tasks_per_repo": tasks_per_repo,
    }


def build_report(
    rows: list[dict[str, Any]],
    *,
    weights: dict[str, float] | None = None,
    disagreement_rate: float = 0.20,
    effect: float = 0.05,
) -> dict[str, Any]:
    """汇总一份统计报告; 区间样本不足时如实降级为 unknown 而不是拒绝."""
    report: dict[str, Any] = {
        "official_score": None,
        "purpose": "配对试验的统计与样本量（方案 §5.4 细则）",
        "n_pairs": len(rows),
        "per_repo": per_repo(rows),
        "leave_one_repo_out": leave_one_repo_out(rows),
        "sample_size_example": required_counts(10, disagreement_rate, effect, 0.0),
    }
    try:
        report["bootstrap"] = paired_bootstrap(rows)
    except DMSAError as exc:
        report["bootstrap"] = {"status": "insufficient_support", "reason": str(exc)}
    if weights is not None:
        report["traffic_weighted"] = traffic_weighted_mean(rows, weights)
    report["caveats"] = (
        "区间基于两级成组重抽样, 少数仓时只作诊断; 样本量是正态近似 + 设计效应"
        "校正, 不是功效模拟; 全部为本地代理指标。"
    )
    return report


def main() -> None:
    """按命令行读配对行并落盘统计报告。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, required=True, help="臂级回执或已配对行文件")
    parser.add_argument("--baseline-arm", default=None)
    parser.add_argument("--candidate-arm", default=None)
    parser.add_argument("--weights", type=Path, default=None, help="各仓流量权重 JSON")
    parser.add_argument("--disagreement", type=float, default=0.20)
    parser.add_argument("--effect", type=float, default=0.05)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    weights = json.loads(args.weights.read_text("utf8")) if args.weights else None
    rows = load_paired_rows(
        args.result, baseline_arm=args.baseline_arm, candidate_arm=args.candidate_arm
    )
    payload = build_report(
        rows,
        weights=weights,
        disagreement_rate=args.disagreement,
        effect=args.effect,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info("trial stats written", output=str(args.output), pairs=len(rows))


if __name__ == "__main__":
    main()
