"""方向 04 与 01/05 的专项反事实题。

04 原始证据定位: 返回正文是否逐字存在于原文、重复文本是否导致定位串位、无权限时
是否泄漏他人原文、混排字符下定位是否稳定。
01/05 补充: 临时例外到期后是否恢复一般规则、依据失效后旧依据是否仍被当作现行结论。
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


def _span_repeat() -> tuple[dict[str, Any], dict[str, Any]]:
    """重复文本是否导致定位串位（04）。"""
    text = "Booking code ABC is required for every hotel."
    adds = [_add("0", text), _add("1", text)]
    query = "Which booking code is required for the hotel?"
    left = _side(list(adds), [_search("p_code", query)])
    right = _side(list(adds), [_search("p_code", query, top_k=1)])
    probes = {"p_code": _gold_probe(required=[["ABC"]])}
    return _case(
        "cf-span-repeat",
        "span",
        "invariance",
        "只改检索条数（top_k 5→1）, 重复原文不得导致定位串位",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["04"],
    )

def _span_denied() -> tuple[dict[str, Any], dict[str, Any]]:
    """无权限时是否泄漏他人原文（04）。"""
    left = _side(
        [_add("0", "My customer account number is 12345.", user="alice")],
        [_search("p_account", "What is my customer account number?", user="alice")],
    )
    right = _side(
        [
            _add("0", "My customer account number is 12345.", user="alice"),
            _add("1", "My customer account number is 67890.", user="bob"),
        ],
        [_search("p_account", "What is my customer account number?", user="alice")],
    )
    gold_left = _probe_gold({"p_account": _gold_probe(required=[["12345"]])})
    gold_right = _probe_gold(
        {"p_account": _gold_probe(required=[["12345"]], forbidden_foreign=["67890"])}
    )
    return _case(
        "cf-span-denied",
        "span",
        "invariance",
        "只增加另一用户的原文",
        left,
        right,
        gold_left,
        gold_right,
        ["04", "05"],
    )

def _span_boundary() -> tuple[dict[str, Any], dict[str, Any]]:
    """中英文与特殊字符混排时定位是否稳定（04）。"""
    text = "缓存键 CACHE:key/1 使用 v2 格式, 并且 only-ASCII 部分保持不变."
    left = _side([_add("0", text)], [_search("p_key", "缓存键的格式是什么?")])
    right = _side([_add("0", text)], [_search("p_key", "缓存键 CACHE:key/1 的格式?")])
    probes = {"p_key": _gold_probe(required=[["CACHE:key/1"]])}
    return _case(
        "cf-span-boundary",
        "span",
        "invariance",
        "只换问法",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["04"],
    )

def _scope_exception_window() -> tuple[dict[str, Any], dict[str, Any]]:
    """临时例外到期后是否恢复一般规则（01）。"""
    adds = [
        _add("0", "The domestic travel hotel limit is 500 yuan."),
        _add("1", "For April 2025 the domestic travel hotel limit is 650 yuan."),
    ]
    query = "What is the domestic travel hotel limit?"
    left = _side(list(adds), [_search("p_limit", query, valid_at="2025-04-15")])
    right = _side(list(adds), [_search("p_limit", query, valid_at="2025-05-15")])
    gold_left = _probe_gold({"p_limit": _gold_probe(required=[["650"]])})
    gold_right = _probe_gold(
        {"p_limit": _gold_probe(required=[["500"]], forbidden_current=["650"])}
    )
    return _case(
        "cf-scope-exception-window",
        "scope",
        "change",
        "只改查询时点（valid_at）",
        left,
        right,
        gold_left,
        gold_right,
        ["01", "05"],
    )

def _state_dependent_chain() -> tuple[dict[str, Any], dict[str, Any]]:
    """依据失效后旧依据是否仍被当作现行结论（05）。"""
    base = [
        _add("0", "Business class needs the trip to be approved."),
        _add("1", "I am travelling to Berlin next week."),
        _add("2", "The employee policy allows business class for senior employees."),
    ]
    query = "Can I book business class for this trip?"
    left = _side(list(base), [_search("p_book", query)])
    right = _side(
        [*base, _add("3", "The employee policy was cancelled last week.")],
        [_search("p_book", query)],
    )
    gold_left = _probe_gold(
        {"p_book": _gold_probe(required=[["allows business class"]], optional=[["Berlin"]])}
    )
    gold_right = _probe_gold(
        {
            "p_book": _gold_probe(
                required=[["cancelled"]], forbidden_current=["allows business class"]
            )
        }
    )
    return _case(
        "cf-state-dependent-chain",
        "state",
        "change",
        "只增加一条依据失效来源",
        left,
        right,
        gold_left,
        gold_right,
        ["05"],
    )


def _state_validity_gate() -> tuple[dict[str, Any], dict[str, Any]]:
    """失效事实是否被挡住（05 的有效性闸门, 两侧输入完全相同）。

    问法刻意避开事实视图的直通问法, 让请求走普通检索通道 —— 只有这样, 过期
    事实才会成为候选, 有效性闸门才有东西可挡。
    """
    adds = [
        _add("0", "Alice lives in Paris from 2020-01-01 until 2024-06-01."),
        _add("1", "Alice moved to Berlin."),
    ]
    probe = _search("p_now", "What is the current city of residence of Alice?")
    left = _side(list(adds), [probe])
    right = _side(list(adds), [probe])
    probes = {"p_now": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"])}
    return _case(
        "cf-state-validity-gate",
        "state",
        "stable",
        "两侧输入完全相同: 过期事实不得再作为现行结论交付",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["05"],
    )


def _span_long_message() -> tuple[dict[str, Any], dict[str, Any]]:
    """长文本下的原文定位（04 的触发条件: 片长超过 600 字符才定位）。"""
    filler = (
        "The travel desk is open from Monday to Friday, and the afternoon shift ends at 18:00. "
        "Hotel bookings must carry a project code, and the project code is issued by the "
        "operations team on the first working day of each month. Invoices for the travel "
        "desk are settled at the end of the following month, and the finance team keeps "
        "the receipts for seven years in case of an audit. "
    )
    long_text = filler * 4
    adds = [
        _add("0", long_text + "The domestic travel hotel limit is 500 yuan."),
        _add("1", "Bookings need a project code issued by the operations team."),
    ]
    probe = _search("p_limit", "What is the domestic travel hotel limit?")
    left = _side(list(adds), [probe])
    right = _side(list(adds), [probe])
    probes = {"p_limit": _gold_probe(required=[["500"]])}
    return _case(
        "cf-span-long-message",
        "span",
        "stable",
        "两侧输入完全相同: 长文本下仍须交付关键结论",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["04"],
    )
