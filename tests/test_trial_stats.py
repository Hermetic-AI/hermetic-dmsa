"""配对试验统计与样本量工具的测试（goal 提示词 P0-D）.

覆盖: 两级成组自助区间、逐仓结果、去一仓方向、流量加权、样本量正态近似
（总体方案 §5.4 例子的 627/628 校验）、整仓设计效应校正, 以及臂级回执自联。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding.trial_stats import (
    build_report,
    leave_one_repo_out,
    load_paired_rows,
    paired_bootstrap,
    per_repo,
    required_counts,
    sample_size,
    traffic_weighted_mean,
)
from dmsa.errors import DMSAError


def rows() -> list[dict[str, object]]:
    """合成配对行: r1 三题全救回, r2 三题一平两对照全错带坏."""
    out: list[dict[str, object]] = []
    for task in ("t1", "t2", "t3"):
        out.append({"repo": "r1", "task": task, "baseline_pass": 0, "candidate_pass": 1})
    for index, task in enumerate(("u1", "u2", "u3")):
        out.append(
            {
                "repo": "r2",
                "task": task,
                "baseline_pass": 1,
                "candidate_pass": 1 if index < 1 else 0,
            }
        )
    return out


def test_bootstrap_interval_contains_mean_and_is_deterministic() -> None:
    """正常路径: 区间包住均值, 固定种子下可复现."""
    first = paired_bootstrap(rows())
    second = paired_bootstrap(rows())
    assert first == second
    assert first["n_pairs"] == 6
    assert first["n_repos"] == 2
    # r1 三题各 +1, r2 一平两全错各 -1 → 总均值 (3-2)/6 = 1/6
    assert first["mean"] == round(1 / 6, 4)
    assert first["ci95_low"] <= first["mean"] <= first["ci95_high"]


def test_per_repo_and_leave_one_repo_out() -> None:
    """逐仓给出配对数与均值; 去掉主导仓后方向翻转被单独标出."""
    report = per_repo(rows())
    by_repo = {entry["repo"]: entry for entry in report}
    assert by_repo["r1"]["n_pairs"] == 3
    assert by_repo["r1"]["mean_delta"] == 1.0
    assert by_repo["r2"]["baseline_passes"] == 3
    assert by_repo["r2"]["candidate_passes"] == 1
    loo = leave_one_repo_out(rows())
    flips = {entry["excluded_repo"]: entry["direction_flips"] for entry in loo}
    # 全量均值 1/6 > 0; 去掉正贡献的 r1 后 r2 均值 -2/3, 方向翻转; 去掉 r2 仍为正, 不翻转
    assert flips == {"r1": True, "r2": False}


def test_traffic_weighted_mean_requires_full_coverage() -> None:
    """流量加权: 缺仓权重显式报错; 全覆盖时按权重归一加权."""
    with pytest.raises(DMSAError, match="missing traffic weights"):
        traffic_weighted_mean(rows(), {"r1": 3.0})
    report = traffic_weighted_mean(rows(), {"r1": 3.0, "r2": 1.0})
    # r1 均值 1.0, r2 均值 -2/3 → (3*1 + 1*(-2/3)) / 4 = 7/12
    assert report["weighted_mean_delta"] == round(7 / 12, 4)
    assert report["unweighted_mean_delta"] == round(1 / 6, 4)

def test_sample_size_matches_masterplan_example() -> None:
    """样本量: 总体方案 §5.4 的例子（5pp 提升、20% 不一致）应得到约 627/628."""
    n = sample_size(0.20, 0.05)
    assert 627 <= n <= 628
    assert n == 628  # 向上取整按 628 估算
    with pytest.raises(DMSAError):
        sample_size(0.0, 0.05)
    with pytest.raises(DMSAError):
        sample_size(0.2, 1.5)


def test_required_counts_applies_design_effect() -> None:
    """整仓校正: 每仓 10 题、仓内相关 0.1 → 设计效应 1.9, 任务量放大、折算仓数."""
    report = required_counts(10, 0.20, 0.05, 0.1)
    assert report["independent_tasks"] == 628
    assert report["design_effect"] == 1.9
    assert report["required_tasks"] == 1194  # ceil(628 × 1.9)
    assert report["required_repos"] == 120  # ceil(1194 / 10)


def test_bootstrap_rejects_degenerate_inputs() -> None:
    """边界条件: 单仓或少于 4 对时如实报 insufficient_support 而不是给假区间."""
    single = [{"repo": "r1", "task": "t1", "baseline_pass": 0, "candidate_pass": 1}]
    with pytest.raises(DMSAError, match="at least 2 repos"):
        paired_bootstrap(single * 4)


def test_load_paired_rows_joins_arm_receipts(tmp_path: Path) -> None:
    """臂级回执自联: 按 (project, task, noise, repeat) 配对; 孤儿行拒绝不静默丢."""
    receipt = tmp_path / "ablation.json"
    receipt.write_text(
        json.dumps(
            {
                "rows": [
                    {"project": "p", "task": "t1", "noise": "relevant", "repeat": 0,
                     "arm": "base", "pass": False},
                    {"project": "p", "task": "t1", "noise": "relevant", "repeat": 0,
                     "arm": "ev512", "pass": True},
                    {"project": "p", "task": "t2", "noise": "noisy", "repeat": 0,
                     "arm": "base", "pass": True},
                    {"project": "p", "task": "t2", "noise": "noisy", "repeat": 0,
                     "arm": "ev512", "pass": True},
                ]
            }
        ),
        encoding="utf8",
    )
    paired = load_paired_rows(receipt, baseline_arm="base", candidate_arm="ev512")
    assert len(paired) == 2
    first = next(row for row in paired if row["task"] == "t1")
    assert first["candidate_pass"] == 1
    assert first["baseline_pass"] == 0
    # 孤儿行（只有一臂）: 显式拒绝, 不静默丢行
    orphan = tmp_path / "orphan.json"
    orphan.write_text(
        json.dumps(
            {
                "rows": [
                    {"project": "p", "task": "t1", "noise": "relevant", "repeat": 0,
                     "arm": "base", "pass": False},
                ]
            }
        ),
        encoding="utf8",
    )
    with pytest.raises(DMSAError, match="missing one arm"):
        load_paired_rows(orphan, baseline_arm="base", candidate_arm="ev512")


def test_build_report_degrades_bootstrap_gracefully() -> None:
    """汇总: 区间样本不足时报告降级为 insufficient_support, 其余章节照常."""
    few = rows()[:3]  # 单仓 3 对
    report = build_report(few)
    assert report["bootstrap"]["status"] == "insufficient_support"
    assert report["sample_size_example"]["independent_tasks"] == 628
    assert report["official_score"] is None
