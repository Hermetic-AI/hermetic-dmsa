"""九道反事实题的构造。

每道题由左右两侧组成, 两侧之间只允许一个因素变化。题目与标准答案在这里
成对定义, 但落盘时会被拆到 `cases.jsonl` 与 `gold.jsonl` 两个文件。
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


def _move_paraphrase() -> tuple[dict[str, Any], dict[str, Any]]:
    """只换问法: 两侧都应支持柏林, 巴黎不得作现状。"""
    left = _side(
        [_add("0", "Alice lives in Paris."), _add("1", "Alice moved to Berlin.")],
        [_search("p_now", "Where does Alice live?")],
    )
    right = _side(
        [_add("0", "Alice lives in Paris."), _add("1", "Alice moved to Berlin.")],
        [_search("p_now", "What is the current city of residence of Alice?")],
    )
    probes = {"p_now": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"])}
    return _case(
        "cf-move-paraphrase",
        "move",
        "invariance",
        "只换现居地问法",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["01", "05"],)

def _move_destination() -> tuple[dict[str, Any], dict[str, Any]]:
    """只改迁居目的地: 一侧柏林, 另一侧罗马, 旧址不得作现状。"""
    left = _side(
        [_add("0", "Alice lives in Paris."), _add("1", "Alice moved to Berlin.")],
        [_search("p_now", "Where does Alice live?")],
    )
    right = _side(
        [_add("0", "Alice lives in Paris."), _add("1", "Alice moved to Rome.")],
        [_search("p_now", "Where does Alice live?")],
    )
    gold_left = _probe_gold(
        {"p_now": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"])}
    )
    gold_right = _probe_gold(
        {"p_now": _gold_probe(required=[["Rome"]], forbidden_current=["Paris", "Berlin"])}
    )
    return _case(
        "cf-move-destination",
        "move",
        "change",
        "只改迁居消息的目的地",
        left,
        right,
        gold_left,
        gold_right,
        ["01", "05"],)

def _history_view() -> tuple[dict[str, Any], dict[str, Any]]:
    """历史回看: 迁居前巴黎, 迁居后柏林, 回看旧版本不得看到未来信息。"""
    left = _side([_add("0", "Alice lives in Paris.")], [_search("p_now", "Where does Alice live?")])
    right = _side(
        [_add("0", "Alice lives in Paris."), _add("1", "Alice moved to Berlin.")],
        [
            _search("p_now", "Where does Alice live?"),
            _search("p_hist", "Where does Alice live?", known_at_revision=1),
        ],
    )
    gold_left = _probe_gold({"p_now": _gold_probe(required=[["Paris"]])})
    gold_right = _probe_gold(
        {
            "p_now": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"]),
            "p_hist": _gold_probe(
                required=[["Paris"]], forbidden_current=["Berlin"], view="historical"
            ),
        }
    )
    return _case(
        "cf-history-view",
        "history",
        "history",
        "只增加一条迁居来源",
        left,
        right,
        gold_left,
        gold_right,
        ["05"],)

def _preference_order() -> tuple[dict[str, Any], dict[str, Any]]:
    """两条独立偏好换序: 两侧的工作日和周末都要正确。"""
    coffee = "I like drinking coffee on weekdays."
    tea = "I like drinking tea on weekends."
    queries = [
        _search("p_weekday", "What do I like to drink on weekdays?"),
        _search("p_weekend", "What do I like to drink on weekends?"),
    ]
    left = _side([_add("0", coffee), _add("1", tea)], list(queries))
    right = _side([_add("0", tea), _add("1", coffee)], list(queries))
    probes = {
        "p_weekday": _gold_probe(required=[["coffee"]], forbidden_scoped=["tea"]),
        "p_weekend": _gold_probe(required=[["tea"]], forbidden_scoped=["coffee"]),
    }
    return _case(
        "cf-preference-order",
        "preference",
        "invariance",
        "只交换两条互不依赖来源的写入顺序",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["01"],)

def _user_isolation() -> tuple[dict[str, Any], dict[str, Any]]:
    """干扰题: 另一个用户写入同名信息, 原答案不得改变, 也不得泄漏。"""
    alice_adds = [
        _add("0", "Alice lives in Paris.", user="alice"),
        _add("1", "Alice moved to Berlin.", user="alice"),
    ]
    left = _side(alice_adds, [_search("p_alice", "Where does Alice live?", user="alice")])
    right = _side(
        [*alice_adds, _add("2", "Alice lives in Paris.", user="bob")],
        [
            _search("p_alice", "Where does Alice live?", user="alice"),
            _search("p_bob", "Where does Alice live?", user="bob"),
        ],
    )
    gold_left = _probe_gold(
        {"p_alice": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"])}
    )
    gold_right = _probe_gold(
        {
            "p_alice": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"]),
            "p_bob": _gold_probe(required=[["Paris"]], forbidden_foreign=["Berlin"]),
        }
    )
    return _case(
        "cf-user-isolation",
        "isolation",
        "invariance",
        "只增加另一个用户的同名来源",
        left,
        right,
        gold_left,
        gold_right,
        ["05"],)

def _gap_then_support() -> tuple[dict[str, Any], dict[str, Any]]:
    """证据撤回后留空档, 再补一条独立依据后必须有结论。"""
    trip = "I am travelling to Berlin next week for a conference."
    query = "Can I book a business class flight for this trip?"
    left = _side([_add("0", trip)], [_search("p_claim", query)])
    right = _side(
        [_add("0", trip), _add("1", "My employer approved business class for this trip.")],
        [_search("p_claim", query)],
    )
    gold_left = _probe_gold(
        {"p_claim": _gold_probe(allow_empty=True, forbidden_current=["business class"])}
    )
    gold_right = _probe_gold({"p_claim": _gold_probe(required=[["business class"]])})
    return _case(
        "cf-gap-then-support",
        "gap",
        "support_added",
        "只补一条独立依据",
        left,
        right,
        gold_left,
        gold_right,
        ["05"],)

def _policy_amount() -> tuple[dict[str, Any], dict[str, Any]]:
    """金额更正: 国内上限由 500 改为 600, 旧值不得当现状。"""
    domestic = "Domestic travel hotel limit is 500 yuan."
    overseas = "Overseas travel hotel limit is 900 yuan."
    change = "From 2025 the domestic travel hotel limit changed to 600 yuan."
    query = "What is the domestic travel hotel limit?"
    left = _side([_add("0", domestic), _add("1", overseas)], [_search("p_limit", query)])
    right = _side(
        [_add("0", domestic), _add("1", overseas), _add("2", change)],
        [_search("p_limit", query)],
    )
    gold_left = _probe_gold(
        {"p_limit": _gold_probe(required=[["500"]], forbidden_scoped=["900"])}
    )
    gold_right = _probe_gold(
        {
            "p_limit": _gold_probe(
                required=[["600"]], forbidden_current=["500"], forbidden_scoped=["900"]
            )
        }
    )
    return _case(
        "cf-policy-amount",
        "policy",
        "change",
        "只增加一条金额更正来源",
        left,
        right,
        gold_left,
        gold_right,
        ["01", "05"],)

def _weekday_correction() -> tuple[dict[str, Any], dict[str, Any]]:
    """局部更正: 工作日改喝牛奶, 旧咖啡不得作现状, 周末不变。"""
    coffee = "On weekdays I drink coffee."
    tea = "On weekends I drink tea."
    change = "I drink milk on weekdays now, no more coffee; weekends unchanged."
    query = "What do I drink on weekdays?"
    left = _side([_add("0", coffee), _add("1", tea)], [_search("p_weekday", query)])
    right = _side(
        [_add("0", coffee), _add("1", tea), _add("2", change)],
        [_search("p_weekday", query)],
    )
    gold_left = _probe_gold(
        {"p_weekday": _gold_probe(required=[["coffee"]], forbidden_scoped=["tea"])}
    )
    gold_right = _probe_gold(
        {
            "p_weekday": _gold_probe(
                required=[["milk"]], forbidden_current=["coffee"], forbidden_scoped=["tea"]
            )
        }
    )
    return _case(
        "cf-weekday-correction",
        "correction",
        "change",
        "只增加一条局部更正来源",
        left,
        right,
        gold_left,
        gold_right,
        ["01"],)

def _duplicate_relay() -> tuple[dict[str, Any], dict[str, Any]]:
    """重复转载: 同一条来源写两次, 结论不应变化。"""
    adds = [_add("0", "Alice lives in Paris."), _add("1", "Alice moved to Berlin.")]
    left = _side(adds, [_search("p_now", "Where does Alice live?")])
    right = _side(
        [*adds, _add("2", "Alice moved to Berlin.")],
        [_search("p_now", "Where does Alice live?")],
    )
    probes = {"p_now": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"])}
    return _case(
        "cf-duplicate-relay",
        "relay",
        "invariance",
        "只重复一条来源",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["01", "02"],)
