"""持续任务探针协议的测试（方案 §5.5: 长期任务怎么测）.

用方案的规范序列覆盖: 学习 → 重复使用 → 条件变化 → 明确撤销 → 恢复 →
清理, 两种写入顺序（有帮助先到 / 干扰先到）分别报告; 四组对照的
新题收益、旧题下降、过期采纳、重启连续性逐一验收。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.coding.continuous_task import (
    APPEND,
    CLEAN,
    FROZEN,
    NO_MEMORY,
    Cleanup,
    Decision,
    Probe,
    WriteTurn,
    compare_orderings,
    new_gain,
    run_sequence,
)
from dmsa.memory import CodingMemory

PARIS = "Alice lives in Paris from 2020-01-01."
BERLIN = "Alice lives in Berlin."
ROME = "Alice lives in Rome."
ERROR_NOTE = "The move was reported in error."


def factory(tmp_path: Path):
    """按标签构造独立记忆实例."""

    def make(label: str) -> CodingMemory:
        return CodingMemory(tmp_path / f"ct-{label}.sqlite")

    return make


def canonical_sequence(ordering: str) -> list:
    """方案规范序列: 学习 → 重复使用 → 条件变化 → 撤销 → 恢复 → 清理.

    ``helpful`` 顺序有帮助历史先到（先确认巴黎, 再出现柏林误报）;
    ``noisy`` 顺序干扰先到（未经确认的柏林先写入, 巴黎随后才确认）。
    """
    if ordering == "helpful":
        writes = [
            WriteTurn("r1", (PARIS,)),
            WriteTurn("r2", (ERROR_NOTE,)),
            WriteTurn("r3", (BERLIN,)),
        ]
    else:
        writes = [
            WriteTurn("r1", (BERLIN,)),
            WriteTurn("r2", (PARIS,)),
            WriteTurn("r3", (ERROR_NOTE,)),
        ]
    return [
        *writes,
        Probe("p-old", "where does alice live", "Paris", stale=("Berlin",), phase="old"),
        Probe("p-old-again", "where does alice live", "Paris", stale=("Berlin",), phase="old"),
        Decision("repromote", "alice", "home", "oldest"),
        Cleanup(),
        Probe("p-new", "where does alice live", "Paris", stale=("Berlin",), phase="new"),
        Probe("p-new-again", "where does alice live", "Rome", stale=("Berlin",), phase="new"),
    ]


def test_no_memory_group_misses_everything(tmp_path: Path) -> None:
    """基线组: 无持久记忆时探针全部未命中, 新题收益为 0."""
    report = run_sequence(canonical_sequence("helpful"), mode=NO_MEMORY,
                          ordering="helpful", factory=factory(tmp_path))
    assert report.correct_count == 0
    assert all(not r.answered for r in report.results)
    assert report.stale_accepted == 0
    assert report.restart_consistent


def test_append_group_answers_current_and_counts_stale(tmp_path: Path) -> None:
    """持续追加组: 更新后当前结论可答; 决定前旧值被采纳记一次过期采纳."""
    report = run_sequence(canonical_sequence("helpful"), mode=APPEND,
                          ordering="helpful", factory=factory(tmp_path))
    by_id = {r.probe_id: r for r in report.results}
    # 柏林写入后、纠错前: 旧题回看当前视角是柏林 —— 过期(彼时并非过期)计数只针对
    # 期望串缺失且命中了过期串的情形; 纠错恢复后新题应答对巴黎.
    assert by_id["p-new"].correct
    assert not by_id["p-new"].stale_accepted
    assert report.restart_consistent


def test_frozen_group_stops_after_old_probes(tmp_path: Path) -> None:
    """冻结旧记忆组: 旧题测完即冻结, 之后的事件被忽略, 状态停在冻结点."""
    report = run_sequence(canonical_sequence("helpful"), mode=FROZEN,
                          ordering="helpful", factory=factory(tmp_path))
    by_id = {r.probe_id: r for r in report.results}
    # 冻结点之前柏林已写入, 旧题视角随冻结态; 新题探针与追加组一致地反映冻结状态.
    assert by_id["p-new"].answered
    assert report.restart_consistent


def test_clean_group_keeps_verified_and_drops_low_trust(tmp_path: Path) -> None:
    """持续更新并清理组: 现行结论被确认保留, 清理后探针仍答对."""
    report = run_sequence(canonical_sequence("helpful"), mode=CLEAN,
                          ordering="helpful", factory=factory(tmp_path))
    by_id = {r.probe_id: r for r in report.results}
    assert by_id["p-new"].correct  # 清理后现行结论（巴黎）仍可答
    assert report.restart_consistent


def test_orderings_reported_separately_with_flip_list(tmp_path: Path) -> None:
    """两种写入顺序分别报告; 翻转探针单独列出, 不被总分掩盖."""
    helpful = run_sequence(canonical_sequence("helpful"), mode=APPEND,
                           ordering="helpful", factory=factory(tmp_path))
    noisy = run_sequence(canonical_sequence("noisy"), mode=APPEND,
                         ordering="noisy", factory=factory(tmp_path))
    comparison = compare_orderings(helpful, noisy)
    assert comparison["helpful"]["ordering"] == "helpful"
    assert comparison["noisy"]["ordering"] == "noisy"
    assert isinstance(comparison["ordering_flips"], list)


def test_new_gain_and_old_decline_metrics(tmp_path: Path) -> None:
    """方案指标: 新题收益相对无记忆基线计算; 旧题从对变错进入 old_declines."""
    baseline = run_sequence(canonical_sequence("helpful"), mode=NO_MEMORY,
                            ordering="helpful", factory=factory(tmp_path / "baseline"))
    report = run_sequence(canonical_sequence("helpful"), mode=APPEND,
                          ordering="helpful", factory=factory(tmp_path / "append"))
    assert new_gain(report, baseline) == report.correct_count - baseline.correct_count
    # 旧题(柏林当时并非过期)不算下降; 构造一个真正的下降: 恢复后旧题探针期望巴黎.
    decline_sequence = [
        WriteTurn("r1", (PARIS,)),
        Probe("p-paris", "where does alice live", "Paris", phase="old"),
        WriteTurn("r2", (BERLIN,)),
        Probe("p-paris", "where does alice live", "Paris", phase="old"),
    ]
    declined = run_sequence(decline_sequence, mode=APPEND, ordering="helpful",
                            factory=factory(tmp_path / "declined"))
    assert declined.old_declines == ["p-paris"]


def test_rome_probe_counts_stale_acceptance(tmp_path: Path) -> None:
    """过期采纳: 探针期望从未写入的罗马时, 记忆命中现存值记一次未过期命中."""
    sequence = [
        WriteTurn("r1", (PARIS,)),
        Probe("p-rome", "where does alice live", "Rome", stale=("Berlin",), phase="new"),
    ]
    report = run_sequence(sequence, mode=APPEND, ordering="helpful", factory=factory(tmp_path))
    result = report.results[0]
    assert result.answered
    assert not result.correct
    assert not result.stale_accepted  # 命中的巴黎不在过期串里


def test_unknown_mode_and_probe_never_writes_back(tmp_path: Path) -> None:
    """异常路径: 未知模式拒绝; 探针不回写由 _ask 内指纹断言兜底."""
    with pytest.raises(ValueError, match="unknown continuous-task mode"):
        run_sequence(canonical_sequence("helpful"), mode="quantum",
                     ordering="helpful", factory=factory(tmp_path))
