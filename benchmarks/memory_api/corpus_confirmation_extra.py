"""补充确认题（联合复测之后补建）。

**为什么单独成集**: 前 8 道未见确认集（``corpus_confirmation.py``）是在联合复测
之前冻结的, 用来检验「开发集上的收益能不能离开开发样例成立」。复测发现核心组
的收益只来自 05 的有效性闸门（它只在**事实失效**时介入）, 而前 8 道题里没有
这一类题, 于是确认集上测不出差别 —— 这是确认集的**覆盖缺口**, 不是收益造假。

处理方式: **不改前 8 道题**, 另建这一组补充题, 单独跑、单独报, 并注明它是
联合复测之后补建的。它没有参与任何评分规则的调试（评分器版本未变）,
但不能与前 8 道混算成一个「未见样本」数字。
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


def _expired_membership() -> tuple[dict[str, Any], dict[str, Any]]:
    """同一条事实在两段有效期之间切换, 过期那段不得再交付（05 的闸门）。"""
    adds = [
        _add("0", "My gym membership is valid from 2020-01-01 until 2024-12-31."),
        _add("1", "My gym membership is valid from 2026-03-01 until 2027-03-01."),
    ]
    probe = _search("p_end", "When does my gym membership expire?")
    left = _side(list(adds), [probe])
    right = _side(list(adds), [probe])
    probes = {
        "p_end": _gold_probe(required=[["2027-03-01"]], forbidden_current=["2024-12-31"])
    }
    return _case(
        "cf-confirm-extra-expired-membership",
        "confirmation-extra",
        "stable",
        "两侧输入完全相同: 过期的那段有效期不得再交付",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["05"],
    )


def _expired_ticket() -> tuple[dict[str, Any], dict[str, Any]]:
    """过期车票同理（换一个领域, 确认结论不依赖单一表述）。"""
    adds = [
        _add("0", "My rail pass is valid from 2020-06-01 until 2025-02-28."),
        _add("1", "My rail pass is valid from 2026-03-01 until 2027-02-28."),
    ]
    probe = _search("p_end", "When does my rail pass expire?")
    left = _side(list(adds), [probe])
    right = _side(list(adds), [probe])
    probes = {
        "p_end": _gold_probe(required=[["2027-02-28"]], forbidden_current=["2025-02-28"])
    }
    return _case(
        "cf-confirm-extra-expired-ticket",
        "confirmation-extra",
        "stable",
        "两侧输入完全相同: 过期的那段有效期不得再交付",
        left,
        right,
        _probe_gold(dict(probes)),
        _probe_gold(dict(probes)),
        ["05"],
    )


def all_extra_cases() -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """补充确认题。"""
    return [_expired_membership(), _expired_ticket()]


__all__ = ["all_extra_cases"]
