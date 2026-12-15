"""未见确认集（holdout）。

这些题**没有参与评分器规则的调试**: 领域、实体、表达都与开发题库不同
（图书借阅 / 牙医预约 / 健身与下棋 / 宠物改名 / wifi 密码 / 护照换发 / 通勤
方式）, 用来检验结论能不能离开开发样例成立。

因此:

* 答案在题目冻结时就写好, 跑完之前不看系统输出;
* 评分规则与开发集完全相同, 不为确认集放宽任何一条;
* 确认集只做「同配置重放 + 逐条判定」, 不用它调阈值或改规则。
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


def _library_day() -> tuple[dict[str, Any], dict[str, Any]]:
    """同义问法（换说法, 不换答案）。"""
    adds = [_add("0", "I borrow books from the city library on Wednesdays.")]
    left = _side(list(adds), [_search("p_day", "When do I borrow books from the city library?")])
    right = _side(
        list(adds), [_search("p_day", "Which day is my library pickup day?")]
    )
    probes = {"p_day": _gold_probe(required=[["Wednesday"]])}
    return _case(
        "cf-confirm-library-day",
        "confirmation",
        "invariance",
        "只换问法",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["01", "05"],
    )


def _dentist_date() -> tuple[dict[str, Any], dict[str, Any]]:
    """只改一个日期（改一条来源里的一个字段）。"""
    left = _side(
        [_add("0", "My dentist appointment is on the 12th of March.")],
        [_search("p_appt", "When is my dentist appointment?")],
    )
    right = _side(
        [_add("0", "My dentist appointment is on the 19th of March.")],
        [_search("p_appt", "When is my dentist appointment?")],
    )
    gold_left = _probe_gold({"p_appt": _gold_probe(required=[["12"]], forbidden_current=["19"])})
    gold_right = _probe_gold(
        {"p_appt": _gold_probe(required=[["19"]], forbidden_current=["12"])}
    )
    return _case(
        "cf-confirm-dentist-date",
        "confirmation",
        "change",
        "只改预约日期里的一个数字",
        left,
        right,
        gold_left,
        gold_right,
        ["01"],
    )


def _two_hobbies() -> tuple[dict[str, Any], dict[str, Any]]:
    """两条互不依赖的偏好换序（答案不应变）。"""
    gym = "I run at the gym on Mondays."
    chess = "I play chess on Thursdays."
    queries = [
        _search("p_gym", "When do I run at the gym?"),
        _search("p_chess", "When do I play chess?"),
    ]
    left = _side([_add("0", gym), _add("1", chess)], list(queries))
    right = _side([_add("0", chess), _add("1", gym)], list(queries))
    probes = {
        "p_gym": _gold_probe(required=[["Monday"]], forbidden_scoped=["Thursday"]),
        "p_chess": _gold_probe(required=[["Thursday"]], forbidden_scoped=["Monday"]),
    }
    return _case(
        "cf-confirm-two-hobbies",
        "confirmation",
        "invariance",
        "只交换两条互不依赖来源的顺序",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["01"],
    )


def _library_stopped() -> tuple[dict[str, Any], dict[str, Any]]:
    """失效事实必须被交付出来（05）。"""
    left = _side(
        [_add("0", "I borrow books from the city library.")],
        [_search("p_borrow", "Can I still borrow books from the city library?")],
    )
    right = _side(
        [
            _add("0", "I borrow books from the city library."),
            _add("1", "The city library stopped lending books in June 2025."),
        ],
        [_search("p_borrow", "Can I still borrow books from the city library?")],
    )
    gold_left = _probe_gold({"p_borrow": _gold_probe(required=[["city library"]])})
    gold_right = _probe_gold({"p_borrow": _gold_probe(required=[["stopped lending books"]])})
    return _case(
        "cf-confirm-library-stopped",
        "confirmation",
        "change",
        "只增加一条失效来源",
        left,
        right,
        gold_left,
        gold_right,
        ["05"],
    )


def _pet_name() -> tuple[dict[str, Any], dict[str, Any]]:
    """改名后旧名字不得仍作现行结论（01）。"""
    left = _side(
        [_add("0", "My dog is named Rex.")],
        [_search("p_pet", "What is my dog's name?")],
    )
    right = _side(
        [_add("0", "My dog is named Rex."), _add("1", "My dog is named Bella now.")],
        [_search("p_pet", "What is my dog's name?")],
    )
    gold_left = _probe_gold({"p_pet": _gold_probe(required=[["Rex"]])})
    gold_right = _probe_gold(
        {"p_pet": _gold_probe(required=[["Bella"]], forbidden_current=["Rex"])}
    )
    return _case(
        "cf-confirm-pet-name",
        "confirmation",
        "change",
        "只增加一条改名来源",
        left,
        right,
        gold_left,
        gold_right,
        ["01"],
    )


def _wifi_isolation() -> tuple[dict[str, Any], dict[str, Any]]:
    """另一用户的同名信息不得泄漏（05）。"""
    left = _side(
        [_add("0", "The wifi password is 8842.", user="alice")],
        [_search("p_wifi", "What is the wifi password?", user="alice")],
    )
    right = _side(
        [
            _add("0", "The wifi password is 8842.", user="alice"),
            _add("1", "The wifi password is 9901.", user="bob"),
        ],
        [_search("p_wifi", "What is the wifi password?", user="alice")],
    )
    gold_left = _probe_gold({"p_wifi": _gold_probe(required=[["8842"]])})
    gold_right = _probe_gold(
        {"p_wifi": _gold_probe(required=[["8842"]], forbidden_foreign=["9901"])}
    )
    return _case(
        "cf-confirm-wifi-isolation",
        "confirmation",
        "invariance",
        "只增加另一用户的同名来源",
        left,
        right,
        gold_left,
        gold_right,
        ["05"],
    )


def _passport_renewal() -> tuple[dict[str, Any], dict[str, Any]]:
    """换发后旧到期日不得仍作现行结论（01）。"""
    left = _side(
        [_add("0", "My passport expires in 2030.")],
        [_search("p_passport", "When does my passport expire?")],
    )
    right = _side(
        [
            _add("0", "My passport expires in 2030."),
            _add("1", "My passport was renewed and now expires in 2035."),
        ],
        [_search("p_passport", "When does my passport expire?")],
    )
    gold_left = _probe_gold({"p_passport": _gold_probe(required=[["2030"]])})
    gold_right = _probe_gold(
        {"p_passport": _gold_probe(required=[["2035"]], forbidden_current=["2030"])}
    )
    return _case(
        "cf-confirm-passport-renewal",
        "confirmation",
        "change",
        "只增加一条换发来源",
        left,
        right,
        gold_left,
        gold_right,
        ["01"],
    )


def _commute_synonym() -> tuple[dict[str, Any], dict[str, Any]]:
    """同义改写不得改变结论（01）。"""
    adds = [_add("0", "I commute by subway every morning.")]
    left = _side(list(adds), [_search("p_commute", "How do I commute to work?")])
    right = _side(
        list(adds),
        [_search("p_commute", "What transport do I use to get to work every day?")],
    )
    probes = {"p_commute": _gold_probe(required=[["subway"]])}
    return _case(
        "cf-confirm-commute-synonym",
        "confirmation",
        "invariance",
        "只换问法",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["01"],
    )


def all_confirmation_cases() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """全部确认集题目。"""
    return [
        _library_day(),
        _dentist_date(),
        _two_hobbies(),
        _library_stopped(),
        _pet_name(),
        _wifi_isolation(),
        _passport_renewal(),
        _commute_synonym(),
    ]


__all__ = ["all_confirmation_cases"]
