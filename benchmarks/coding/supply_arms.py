"""四臂证据供给 harness（方案 §5.2 第二轮「找原因」实验的供给侧）.

同一上下文前缀、同一来源池、相同实际可见预算下, 四种供给方式各自产出
一段证据正文, 供解题器按臂重放:

- **A 普通相关片段**: 来源池按原顺序全量拼接、截断到预算 —— 只找相关信息
  能到哪里;
- **B 系统自动挑**: 与解题器适配器（``solver_delivery``）共用同一决策入口
  ``plan_delivery``, 任务条件显式传入, 从池里挑最小区分性证据集 —— 当前
  方法能否自动挑到有用依据; 最小集为空是合法结果（空供给）, **不回退**;
- **C 人工挑**: 人工标注的可区分证据（oracle 文件按任务给出）—— 可信历史
  在这套解题器上的可达参考;
- **D 同源同长不区分**: 与 C 等长、主题相关、但不含调用方显式给出的任何
  区分性内容（检查节点 + 修法要点行）—— 实际收益是否来自区分能力;
  凑不出等长就如实给短文本, **不用换行补齐**。

对照有效性可机器校验（:func:`contrast_validity`）: C 与 D 字符与模型 token
必须同时等长, 且 D 不得包含区分性内容清单中的任何一项; 未提供清单时无法
核对泄漏, 如实记 ``unverified_contrast``。违规即 ``invalid_contrast``,
解题器侧必须停跑。判读顺序按方案: 先看 C 与 D; C 明显好于 D 而 B 落后 C,
再查写入、召回、选择与裁剪。全部数字是本地代理指标。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from dmsa.errors import DMSAError
from dmsa.gradient.conditional_delivery import EvidenceUnit, plan_delivery
from dmsa.memory import estimate_tokens

ARM_A = "A_plain"
ARM_B = "B_auto"
ARM_C = "C_oracle"
ARM_D = "D_same_length_neutral"
ARMS = (ARM_A, ARM_B, ARM_C, ARM_D)

_NODEID_RE = re.compile(r"[\w./-]+\.py::[\w.\[\]-]+(?:::[\w.\[\]-]+)*")
_WORD_RE = re.compile(r"[A-Za-z0-9]{3,}")


@dataclass(frozen=True)
class ArmSupply:
    """一个臂的供给结果."""

    arm: str
    text: str
    n_units: int
    checks: tuple[str, ...]
    chars: int

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化供给."""
        return {
            "arm": self.arm,
            "n_units": self.n_units,
            "checks": list(self.checks),
            "chars": self.chars,
        }


def _join(units: Iterable[EvidenceUnit], budget_chars: int) -> str:
    """拼接证据正文并截断到字符预算."""
    text = "\n".join(unit.content for unit in units)
    return text[:budget_chars]


def build_arm(
    arm: str,
    pool: Sequence[EvidenceUnit],
    *,
    oracle: Sequence[EvidenceUnit] = (),
    budget_chars: int = 2048,
    task_conditions: Sequence[tuple[str, str]] = (),
    discriminating: Sequence[str] = (),
) -> ArmSupply:
    """按臂构造供给正文.

    ``pool`` 是同一来源池; ``oracle`` 只在 C 臂使用（人工挑的证据子集）。
    B 臂与 :func:`benchmarks.coding.solver_delivery.delivery_text` 共用同一
    决策入口 :func:`plan_delivery`, 任务条件必须显式传入; **最小集为空是合法
    结果**（空供给, ``n_units=0``）, 不回退到池首项 —— 回退会让已被否定的
    证据重新进入对照。D 臂以 C 为参照构造同长中性对照, ``discriminating``
    是调用方显式给出的区分性内容（检查节点 + 修法要点行）, D 臂不得含有
    其中任何一项。
    """
    if arm not in ARMS:
        raise ValueError(f"unknown supply arm: {arm}")
    if arm == ARM_A:
        text = _join(pool, budget_chars)
        return ArmSupply(arm, text, len(pool), _checks_of(text), len(text))
    if arm == ARM_B:
        plan = plan_delivery(pool, task_conditions=tuple(task_conditions))
        text = _join(plan.minimal, budget_chars)
        return ArmSupply(arm, text, len(plan.minimal), _checks_of(text), len(text))
    if arm == ARM_C:
        if not oracle:
            raise DMSAError("arm C requires oracle (human-picked) evidence")
        text = _join(oracle, budget_chars)
        return ArmSupply(arm, text, len(oracle), _checks_of(text), len(text))
    return _build_neutral_twin(pool, oracle, budget_chars, discriminating)


def _checks_of(text: str) -> tuple[str, ...]:
    """返回正文里的全部区分性检查节点."""
    seen: list[str] = []
    for match in _NODEID_RE.finditer(text):
        node = match.group(0)
        if node not in seen:
            seen.append(node)
    return tuple(seen)


def _related(unit: EvidenceUnit, reference_text: str) -> bool:
    """单元与参照正文是否主题相关: 至少一个子词精确交集."""
    mine = {m.group(0).lower() for m in _WORD_RE.finditer(unit.content)}
    theirs = {m.group(0).lower() for m in _WORD_RE.finditer(reference_text)}
    return bool(mine & theirs)


def _build_neutral_twin(
    pool: Sequence[EvidenceUnit],
    oracle: Sequence[EvidenceUnit],
    budget_chars: int,
    discriminating: Sequence[str],
) -> ArmSupply:
    """构造 D 臂: 与 C 同源同长、主题相关、不含任何区分性内容.

    ``discriminating`` 由调用方显式给出（检查节点 + 修法要点行）—— 只排除
    检查节点不够: C 的说明行里可能带着修法本身, 搬进 D 就泄漏了区分性信息。
    拼接后截断到预算与 C 的长度; **不再用换行补齐凑等长** —— 凑出来的等长
    是假对照, 长度不足由 :func:`contrast_validity` 如实判无效。
    """
    if not oracle:
        raise DMSAError("arm D requires oracle (human-picked) evidence as its twin")
    if not discriminating:
        raise DMSAError(
            "arm D requires explicit discriminating content (checks + fix key lines); "
            "检查节点单独不够, 修法文本本身也是区分性内容"
        )
    c_text = _join(oracle, budget_chars)
    markers = tuple(dict.fromkeys(discriminating))
    oracle_ids = {unit.source_id for unit in oracle}
    parts: list[str] = []
    for unit in pool:
        if unit.source_id in oracle_ids:
            continue
        if any(item in unit.content for item in markers):
            continue  # 含区分性内容: 对 D 而言不再「不区分」
        if not _related(unit, c_text):
            continue
        parts.append(unit.content)
    for unit in oracle:  # C 的非区分性说明行可作补充 (同源)
        for line in unit.content.splitlines():
            if line.strip() and not any(item in line for item in markers):
                parts.append(line)
    text = "\n".join(parts)
    text = text[:budget_chars]
    if len(text) > len(c_text):
        text = text[: len(c_text)]
    return ArmSupply(ARM_D, text, len(parts), _checks_of(text), len(text))


def contrast_validity(
    supply_c: ArmSupply, supply_d: ArmSupply, *, discriminating: Sequence[str] = ()
) -> dict[str, Any]:
    """校验 C/D 对照是否成立: 字符与模型 token 同时等长, 且 D 无区分性内容.

    ``discriminating`` 是构造 D 臂时用的区分性内容清单; 为空时无法核对泄漏,
    如实判为无效（``unverified``）而不是默认通过。
    """
    same_length = supply_c.chars == supply_d.chars
    tokens_c = estimate_tokens(supply_c.text)
    tokens_d = estimate_tokens(supply_d.text)
    token_equal = tokens_c == tokens_d
    markers = tuple(dict.fromkeys(discriminating))
    leaked = [item for item in markers if item in supply_d.text]
    verified = bool(markers)
    valid = same_length and token_equal and verified and not leaked
    if not verified:
        verdict = "unverified_contrast"
    elif valid:
        verdict = "valid_contrast"
    else:
        verdict = "invalid_contrast"
    return {
        "valid_contrast": valid,
        "same_length": same_length,
        "token_equal": token_equal,
        "tokens_c": tokens_c,
        "tokens_d": tokens_d,
        "discriminating_count": len(markers),
        "leaked_discriminating": leaked,
        "verdict": verdict,
    }


def coverage_compare(supplies: Sequence[ArmSupply]) -> dict[str, Any]:
    """按方案判读顺序对比各臂的区分性检查覆盖.

    先看 C 与 D; C 明显好于 D 而 B 落后 C, 再查写入、召回、选择与裁剪。
    这里只给出每臂覆盖与 B 相对 C 的缺口清单, 不下因果结论。
    """
    by_arm = {supply.arm: supply for supply in supplies}
    missing = [arm for arm in ARMS if arm not in by_arm]
    c_checks = set(by_arm[ARM_C].checks) if ARM_C in by_arm else set()
    return {
        "arms": [supply.to_dict() for supply in supplies],
        "missing_arms": missing,
        "b_checks_missing_from_c_target": sorted(
            set(by_arm[ARM_B].checks) - c_checks if ARM_B in by_arm else set()
        ),
        "note": "先看 C 与 D 的对照有效性; C 明显好于 D 而 B 落后 C 时, 再查写入/召回/选择/裁剪",
    }
