"""按各方向**真实触发条件**补的专项题。

触发条件（从实现读出来, 不是猜的）:

* **02 库内证据复查**（``support_policy_gate`` / ``recheck.plan_recheck``）:
  只有当候选里存在**同键不同值且写入顺序与语义顺序相反**的未消解信号, 并且
  候选正文能推导出修订/引用键时才会真的补查一次; 否则按 ``ordered`` /
  ``healthy`` 停止。本文件的两道题都刻意造出「旧值与新值同键并存」。
* **03 完整证据组合**（``support_sets.select_order``）:
  ① 查询必须能切成多个必需子问题（英文实词/数字/中文词段各算一个）;
  ② 候选必须**装不下** ``top_k`` 或字符预算, 才会走「整组取舍」; 装得下时
  只做成套交付、不改顺序。本文件用多实词英文查询 + 超出 top_k 的候选触发它。
"""

from __future__ import annotations

from typing import Any

from benchmarks.memory_api.corpus_build import (
    _add,
    _case,
    _gold_probe,
    _probe_gold,
    _search,
    _side,
)


def _recheck_conflict() -> tuple[dict[str, Any], dict[str, Any]]:
    """同键新旧值并存（02 的触发形态）: 旧值不得再当现行结论。"""
    adds = [
        _add("0", "The domestic travel hotel limit is 500 yuan."),
        _add("1", "The domestic travel hotel limit is 600 yuan."),
    ]
    probe = _search("p_limit", "What is the domestic travel hotel limit?")
    left = _side(list(adds), [probe])
    right = _side(list(adds), [probe])
    probes = {"p_limit": _gold_probe(required=[["600"]], forbidden_current=["500"])}
    return _case(
        "cf-recheck-conflict",
        "recheck",
        "stable",
        "两侧输入完全相同: 同键新旧值并存时旧值不得作现行结论",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["02"],
    )


def _sets_crowded_budget() -> tuple[dict[str, Any], dict[str, Any]]:
    """候选装不下 top_k 时（03 的触发形态）: 互补证据必须成套交付。"""
    general = "The domestic travel hotel limit is 500 yuan."
    table = "Table B sets the Beijing April limit at 650 yuan."
    adds = [
        _add("0", general),
        _add("1", general),
        _add("2", general),
        _add("3", "Hotel bookings must carry a project code."),
        _add("4", "Invoices are settled at the end of the following month."),
        _add("5", table),
    ]
    query = "What is the Beijing April domestic travel hotel limit?"
    left = _side(list(adds), [_search("p_limit", query, top_k=3)])
    right = _side(list(adds), [_search("p_limit", query, top_k=6)])
    probes = {
        "p_limit": _gold_probe(required=[["650"], ["500"]], optional=[]),
    }
    return _case(
        "cf-sets-crowded-budget",
        "sets",
        "change",
        "只改检索条数（top_k 3→6）, 互补证据须成套交付",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["03"],
    )


__all__ = ["_recheck_conflict", "_sets_crowded_budget"]
