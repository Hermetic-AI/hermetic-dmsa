"""机制预试验的供给侧（goal 提示词 P1-A）: 同一份检索命中, 四组交付方式.

- ``nomem``: 不给记忆（证据正文为空）;
- ``raw``: 简单原文检索 —— 命中按检索名次朴素拼接, 只去掉逐字重复, 截到预算;
- ``rules``: 条件交付规则版（P0-A 修好工程缺陷之后）—— 与解题器适配器
  :func:`benchmarks.coding.solver_delivery.delivery_text` 共用同一决策入口
  ``plan_delivery``: 先按条件对齐分桶、桶内按规范化摘要去重、已否定证据抑制、
  空最小集不回退;
- ``verify_<policy>``: 主动核验版 —— 规则版之上, 按策略在预算内挑检查, 在**截止点
  检出**上各跑一次真实 pytest, 结论行放在证据正文最前。历史失败在当前代码上复现
  （``reproduces``）、已经修好（``already_fixed``）或检查不可用（``unavailable``）
  都如实标注; 被核验的记忆所指的补丁位置作为补读目标交给运行阶段。
  ``never`` 策略不做核验, 证据正文与 ``rules`` 相同 —— 它就是「从不查」的对照臂。

预算口径: 证据正文统一截到 ``BUDGET`` 个模型 token（与既有实验同一窗口函数）;
核验结论行占的是同一份证据预算 —— 检查与补读都计入, 不另加额度。
全部判定行来自真实 pytest; 本模块不调模型。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from benchmarks.coding.check_policies import Checkable, need_of, select_checks
from benchmarks.coding.pilot_arms import (
    NOMEM,
    RAW,
    RULES,
    VERIFY_ARMS,
    PilotError,
    arm_group,
    check_policy,
)
from benchmarks.coding.public_cases import independent_tests
from benchmarks.coding.real_trajectories import classify_exit
from benchmarks.coding.solver_delivery import delivery_text
from dmsa.gradient.conditional_delivery import EvidenceUnit
from dmsa.memory import CodingMemory

DELIVERY_CHARS = 20000
REPRODUCES, ALREADY_FIXED, UNAVAILABLE = "reproduces", "already_fixed", "unavailable"
VERIFY_STATES = (REPRODUCES, ALREADY_FIXED, UNAVAILABLE)
_CHECK_LINE = re.compile(
    r"^(?:验证:\s*)?(?P<node>[\w./-]+\.py(?:::[\w.\[\]-]+)+)\s+PASSED\s*$", re.M
)
# 补丁位置线索: 卡片正文里的 ```diff path=... 或原始差异的 +++ b/<path>, 加 hunk 头的
# 函数 / 类上下文。旧版本的行号只作线索, 用之前必须回到当前版本按 (path, symbol) 解析。
_DIFF_PATH = re.compile(r"```diff path=(?P<card>[\w./-]+)|^\+\+\+ b/(?P<raw>[\w./-]+)", re.M)
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@(?P<ctx>[^\n]*)", re.M)
_EMPTY_LEDGER = {"stages": {}, "per_stage": {}}


@dataclass(frozen=True)
class Supply:
    """一个臂在一道题上的证据供给."""

    arm: str
    text: str
    ledger: dict[str, Any]
    n_hits: int
    meta: dict[str, Any] = field(default_factory=dict)


def dedupe_exact(hits: Sequence[Any]) -> list[Any]:
    """简单原文检索的最小规范化: 逐字相同的正文只留第一条。"""
    seen: set[str] = set()
    kept: list[Any] = []
    for hit in hits:
        content = str(hit.content)
        if content not in seen:
            seen.add(content)
            kept.append(hit)
    return kept


def card_checks(content: str) -> tuple[str, ...]:
    """正文里被验证过的全部检查节点（验证行 ``[验证: ]path::node PASSED``）, 去重保序."""
    return tuple(dict.fromkeys(match.group("node") for match in _CHECK_LINE.finditer(content)))


def patch_target(content: str) -> tuple[str, str] | None:
    """一条证据所指的补丁位置: (补丁所在路径, 第一个 hunk 头的函数或类名).

    路径取卡片正文的 ````` ```diff path= ```` 或原始差异的 ``+++ b/``; 符号取 hunk 头
    ``@@ ... @@ class Foo:`` / ``def foo():`` 的上下文, 没有修饰词时取首个词元。
    解析不出来返回 None —— 不猜位置。
    """
    path = _DIFF_PATH.search(content)
    hunk = _HUNK.search(content)
    if not path or not hunk:
        return None
    context = hunk.group("ctx").strip()
    named = re.match(r"(?:class|def)\s+(\w+)", context)
    if not named:
        return None  # hunk 头不是函数 / 类上下文时不猜符号
    symbol = named.group(1)
    name = path.group("card") or path.group("raw")
    if not name or not symbol:
        return None
    return name, symbol


def _pairs(cond: Any) -> tuple[tuple[str, str], ...]:
    """把 ``episode_versions.cond`` 解析成条件对; 空值或不可解析时视为无条件记录。"""
    if not cond:
        return ()
    try:
        loaded = json.loads(cond) if isinstance(cond, str) else cond
    except ValueError:
        return ()
    if isinstance(loaded, dict):
        return tuple((str(key), str(value)) for key, value in loaded.items())
    if isinstance(loaded, list):
        return tuple((str(key), str(value)) for key, value in loaded)
    return ()


def conditions_of(memory: CodingMemory, scope: str, hit_ids: Sequence[str]) -> dict[str, Any]:
    """各命中所属经验卡的显式条件, 按命中 id 索引。"""
    found: dict[str, Any] = {}
    for hit_id in hit_ids:
        row = memory.store.db.execute(
            "SELECT cond FROM episode_versions WHERE user_id=? AND card=?", (scope, hit_id)
        ).fetchone()
        found[hit_id] = _pairs(row[0]) if row else ()
    return found


def targets_of(hits: Sequence[Any]) -> dict[str, Any]:
    """各命中的补读目标 (补丁所在路径, hunk 上下文符号); 解析不出来时为 None。"""
    return {str(hit.id): patch_target(str(hit.content)) for hit in hits}


def units_of(hits: Sequence[Any], conditions: dict[str, Any] | None) -> list[EvidenceUnit]:
    """命中的交付视图（解析出的结果与检查节点）, 供选检查与审计使用。"""
    known = conditions or {}
    return [EvidenceUnit.from_hit(hit, conditions=known.get(str(hit.id), ())) for hit in hits]


def checkables(units: Sequence[EvidenceUnit]) -> list[Checkable]:
    """把可核验的单元变成待查检查: 每个被验证过的检查节点一条。

    成本代理 = 检查节点 id 的字符数; 信息需求 = 条件 / 结果的不确定度再按名次衰减。
    """
    pending: list[Checkable] = []
    for rank, unit in enumerate(units):
        need = need_of(conditions_unknown=bool(unit.conditions), outcome=unit.outcome, rank=rank)
        for node in card_checks(unit.content):
            pending.append(
                Checkable(unit_id=unit.source_id, check=node, cost=len(node), need=need, rank=rank)
            )
    return pending


def plan_checks(
    units: Sequence[EvidenceUnit], arm: str, *, budget: int, seed: int = 42
) -> list[Checkable]:
    """核验臂要执行的检查清单（按策略与预算选出）; 非核验臂为空。"""
    policy = check_policy(arm)
    if policy is None:
        return []
    return select_checks(checkables(units), policy, budget=budget, seed=seed)


OutcomeKey = tuple[str, str]


def verify(
    selected: Sequence[Checkable], repo: Any, case: dict[str, Any], root: Any
) -> dict[OutcomeKey, str]:
    """在截止点检出上逐个跑检查: 失败 = 历史失败复现, 通过 = 已修好, 其余 = 不可用。

    返回值以 (来源 id, 检查节点) 为键 —— 与 :func:`build_supply` 的 ``outcomes``
    同一键型, 不在字符串键与元组键之间来回转换（转换出过错: 结论行里的检查节点
    曾被写成单个字符）。
    """
    outcomes: dict[OutcomeKey, str] = {}
    for unit in selected:
        key = (unit.unit_id, unit.check)
        if key in outcomes:
            continue
        verdict = classify_exit(
            independent_tests(repo, str(case["revision"]), root, [unit.check])[0]
        )
        outcomes[key] = (
            REPRODUCES
            if verdict == "failed"
            else ALREADY_FIXED
            if verdict == "passed"
            else UNAVAILABLE
        )
    return outcomes


def _verified_supply(
    hits: Sequence[Any],
    conditions: dict[str, Any],
    outcomes: dict[OutcomeKey, str],
    cutoff: str,
) -> tuple[str, Any, dict[str, int]]:
    """核验后的交付: 规则版正文不变, 核验结论行置顶, 台账记到「检查已执行」.

    **不抑制**「已修好」的记忆: 祖先修复在截止点代码上几乎总是已经存在, 把它们
    整条拿掉等于「一律拒用」—— 那正是研究议程要检验的反例。结论行本身告诉模型
    这条修法已在当前代码里, 不要当成待应用的补丁。
    """
    text, ledger = delivery_text(
        hits,
        enabled=True,
        conditions_by_id=conditions,
        budget_chars=DELIVERY_CHARS,
    )
    counts = dict.fromkeys(VERIFY_STATES, 0)
    notes = []
    for unit_id, state in outcomes.items():
        counts[state] += 1
        ledger.record(unit_id[0], "check_executed")
        notes.append(f"[verify {state}] {unit_id[1]} on current {cutoff[:7]}")
    return "\n".join(notes) + ("\n" if notes else "") + text, ledger, counts


def build_supply(
    arm: str,
    hits: Sequence[Any],
    *,
    tokenizer: Any,
    budget: int,
    conditions: dict[str, Any] | None = None,
    outcomes: dict[OutcomeKey, str] | None = None,
    cutoff: str = "",
) -> Supply:
    """按臂构造交给解题器的证据正文（已截到预算个模型 token）。

    ``outcomes`` 是 :func:`verify` 的结果; 核验臂（``never`` 除外）缺它时拒绝构造。
    """
    from benchmarks.coding.budget_inputs import window_at  # 延迟导入: 拉起 tokenizers

    group = arm_group(arm)
    if group == NOMEM:
        return Supply(arm, "", dict(_EMPTY_LEDGER), 0, {"tokens": 0})
    counts: dict[str, int] = {}
    if group == RAW:
        text, ledger = delivery_text(dedupe_exact(hits), enabled=False, budget_chars=DELIVERY_CHARS)
    elif group == RULES or check_policy(arm) == "never":
        text, ledger = delivery_text(
            hits, enabled=True, conditions_by_id=conditions or {}, budget_chars=DELIVERY_CHARS
        )
    elif outcomes is not None:
        text, ledger, counts = _verified_supply(hits, conditions or {}, outcomes, cutoff)
    else:
        raise PilotError(f"verification arm {arm} needs outcomes before supply")
    windowed = window_at(tokenizer, text, budget)
    return Supply(
        arm,
        windowed,
        ledger.snapshot(),
        len(hits),
        {
            "tokens": budget,
            "raw_chars": len(text),
            "raw_digest": hashlib.sha256(text.encode("utf8")).hexdigest(),
            "verification": counts,
        },
    )


def verify_arms() -> tuple[str, ...]:
    """五个核验策略臂名（顺序即 CHECK_POLICIES 顺序）。"""
    return VERIFY_ARMS
