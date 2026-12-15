"""停用策略对照的回归 (任务书: 比较全停、全部来源失效才停、分组、独立全量重算).

对照脚本 ``tools/support_policy_report.py`` 可复算全部规模; 这里在最小的交叉图上固化
它的结论 —— 分组规则与独立全量重算逐节点一致, 另两种策略各自错在该错的地方:
「全停」把所有仍有效的结论都停掉, 「全部来源失效才停」几乎不停止应停的结论。
"""

from __future__ import annotations

from pathlib import Path

from tools.support_policy_report import accuracy


def test_grouped_stopping_matches_the_full_recompute(tmp_path: Path) -> None:
    """正常路径: 12 轮随机撤销后, 增量索引与独立全量重算 0 误停 0 漏停."""
    report = accuracy(tmp_path / "a", 20, 10)

    assert (report["grouped"], report["missed"]) == (0, 0)
    # 真值里既有应保留的也有应停止的结论, 否则对照没有分辨力。
    assert 0 < report["live"] < report["checks"]


def test_the_two_naive_policies_are_wrong_in_opposite_ways(tmp_path: Path) -> None:
    """对照: 全停只产生误停; 全部来源失效才停只产生漏停."""
    report = accuracy(tmp_path / "a", 20, 10)
    should_stop = report["checks"] - report["live"]

    assert report["stop_all"] == report["live"]
    assert 0 < report["any_source"] <= should_stop
