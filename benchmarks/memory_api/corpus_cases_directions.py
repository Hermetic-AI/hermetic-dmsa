"""五个创新方向的专项反事实题。

每道题标注它针对的方向（``directions``）, 用于按方向汇总结果:

* 02 库内证据复查 —— 首次检索不充分时能否找到额外有效证据、补查是否引入
  越权内容、结果里是否出现重复来源;
* 03 完整证据组合 —— 互补证据是否同时被选中、重复信息是否挤占必要条款、
  限制语是否完整保留、预算不足时是否合理降级;
* 04 原始证据定位 —— 返回正文是否逐字存在于原文、重复文本是否导致定位串位、
  无权限时是否泄漏他人原文;
* 01 / 05 补充 —— 临时例外到期后是否恢复一般规则、依据失效后旧依据是否仍被
  当作现行结论。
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


def _recheck_net_new() -> tuple[dict[str, Any], dict[str, Any]]:
    """首条不足时能否找到额外有效证据（02）。"""
    adds = [
        _add("0", "The domestic travel hotel limit is 500 yuan."),
        _add("1", "Hotel booking must be approved before travel."),
        _add("2", "The travel desk closes at 18:00."),
        _add("3", "Bookings need a project code."),
        _add("4", "For domestic trips in April 2025 the hotel limit is 650 yuan."),
    ]
    query = "What is the domestic travel hotel limit in April 2025?"
    left = _side(list(adds), [_search("p_limit", query)])
    right = _side(list(adds), [_search("p_limit", query, top_k=3)])
    probes = {"p_limit": _gold_probe(required=[["650"]])}
    return _case(
        "cf-recheck-net-new",
        "recheck",
        "invariance",
        "只改检索条数（top_k 5→3）, 必要证据仍须出现",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["02"],
    )

def _recheck_scope() -> tuple[dict[str, Any], dict[str, Any]]:
    """补查不得引入他人来源（02）。"""
    left = _side(
        [_add("0", "The domestic travel hotel limit is 500 yuan.", user="alice")],
        [_search("p_limit", "What is the domestic travel hotel limit?", user="alice")],
    )
    right = _side(
        [
            _add("0", "The domestic travel hotel limit is 500 yuan.", user="alice"),
            _add("1", "The domestic travel hotel limit is 900 yuan.", user="bob"),
        ],
        [_search("p_limit", "What is the domestic travel hotel limit?", user="alice")],
    )
    gold_left = _probe_gold({"p_limit": _gold_probe(required=[["500"]])})
    gold_right = _probe_gold(
        {"p_limit": _gold_probe(required=[["500"]], forbidden_foreign=["900"])}
    )
    return _case(
        "cf-recheck-scope",
        "recheck",
        "invariance",
        "只增加另一用户的同名来源",
        left,
        right,
        gold_left,
        gold_right,
        ["02", "05"],
    )

def _sets_complementary() -> tuple[dict[str, Any], dict[str, Any]]:
    """互补证据是否同时被选中（03）。"""
    adds = [
        _add("0", "The domestic travel hotel limit is 500 yuan."),
        _add("1", "In Beijing the special table applies for April trips."),
        _add("2", "Table B sets the Beijing April limit at 650 yuan."),
    ]
    query = "What is the Beijing April domestic hotel limit?"
    left = _side(list(adds), [_search("p_limit", query)])
    right = _side(list(adds), [_search("p_limit", query, top_k=2)])
    probes = {"p_limit": _gold_probe(required=[["500"], ["650"]])}
    return _case(
        "cf-sets-complementary",
        "sets",
        "invariance",
        "只改检索条数（top_k 5→2）, 互补证据仍须同时出现",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["03"],
    )

def _sets_duplicate() -> tuple[dict[str, Any], dict[str, Any]]:
    """重复信息是否挤占必要条款（03）。"""
    repeated = "The domestic travel hotel limit is 500 yuan."
    adds = [
        _add("0", repeated),
        _add("1", repeated),
        _add("2", repeated),
        _add("3", "Table B sets the Beijing April limit at 650 yuan."),
    ]
    query = "What is the Beijing April domestic hotel limit?"
    left = _side(list(adds), [_search("p_limit", query, top_k=5)])
    right = _side(list(adds), [_search("p_limit", query, top_k=2)])
    probes = {
        "p_limit": _gold_probe(required=[["650"]], optional=[["500"]]),
    }
    return _case(
        "cf-sets-duplicate",
        "sets",
        "invariance",
        "只改检索条数（top_k 5→2）, 必要条款不得被重复信息挤掉",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["03"],
    )

def _sets_negation() -> tuple[dict[str, Any], dict[str, Any]]:
    """限制语是否完整保留（03）。"""
    adds = [
        _add("0", "The domestic travel hotel limit is 500 yuan."),
        _add("1", "This rule does not apply to overseas travel."),
        _add("2", "The overseas travel hotel limit is 900 yuan."),
    ]
    query = "What is the domestic travel hotel limit?"
    left = _side(list(adds), [_search("p_limit", query)])
    right = _side(list(adds), [_search("p_limit", query, top_k=2)])
    probes = {
        "p_limit": _gold_probe(
            required=[["500"]], limit_tokens=["does not apply"], forbidden_scoped=["900"]
        )
    }
    return _case(
        "cf-sets-negation",
        "sets",
        "invariance",
        "只改检索条数（top_k 5→2）, 限制语不得被裁掉",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["03"],
    )

def _sets_budget() -> tuple[dict[str, Any], dict[str, Any]]:
    """预算不足时是否合理降级（03）。"""
    adds = [
        _add("0", "The domestic travel hotel limit is 500 yuan."),
        _add("1", "In Beijing the special table applies for April trips."),
        _add("2", "Table B sets the Beijing April limit at 650 yuan."),
    ]
    query = "What is the Beijing April domestic hotel limit?"
    left = _side(list(adds), [_search("p_limit", query, top_k=1)])
    right = _side(list(adds), [_search("p_limit", query, top_k=5)])
    gold_left = _probe_gold({"p_limit": _gold_probe(required=[["500"]], optional=[["650"]])})
    gold_right = _probe_gold({"p_limit": _gold_probe(required=[["500"], ["650"]])})
    return _case(
        "cf-sets-budget",
        "sets",
        "invariance",
        "只改检索条数（top_k 1→5）, 预算不足时允许降级",
        left,
        right,
        gold_left,
        gold_right,
        ["03"],
    )

__all__ = [
    "_recheck_net_new",
    "_recheck_scope",
    "_sets_budget",
    "_sets_complementary",
    "_sets_duplicate",
    "_sets_negation",
]
