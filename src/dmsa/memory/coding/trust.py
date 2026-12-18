"""记忆条目的信任模型: 曝光、确认、反驳与时间衰减.

信任度只由可核验的观测驱动:

- 曝光(retrieved): 条目被检索返回过, 说明它至少与任务相关;
- 确认(confirmed): 反馈显式把该来源标为相关, 是最强的正向证据;
- 反驳(contradicted): 条目出现在失败轨迹的召回集合里, 且反馈判定召回不佳;
- 验证(verified): 任务成功前已确认相关且确实召回该条目, 属于弱正向证据.

没有被观测到的条目保持中性, 只有明确的负面证据才会低于中性值. 信任度
不落库, 由观测计数在读取时推导, 避免缓存与事实不一致.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

BASE_TRUST = 0.5
CONFIRMED_DELTA = 0.15
CONTRADICTED_DELTA = 0.1
VERIFIED_DELTA = 0.05
MIN_TRUST = 0.02
MAX_TRUST = 1.0
DEFAULT_HALF_LIFE_DAYS = 30.0
SECONDS_PER_DAY = 86400.0

# 条目状态: 给冲突处理、合并与装包消费的粗粒度视图.
STATE_NEUTRAL = "neutral"
STATE_TRUSTED = "trusted"
STATE_DISPUTED = "disputed"
STATE_EVICTED = "evicted"
# 连续被反驳达到该次数且反驳超过正向证据时才判为争议条目:
# 单次反驳只降低排序乘子, 不改变状态, 避免一次误判就把条目踢出交付.
DISPUTED_MIN_CONTRADICTIONS = 2


@dataclass(frozen=True)
class MemoryStat:
    """单个记忆条目的观测统计."""

    chunk_id: str
    user_id: str
    retrieved: int = 0
    confirmed: int = 0
    contradicted: int = 0
    verified: int = 0
    evicted: bool = False
    first_revision: int = 0
    created_at: int = 0
    last_used: int | None = None
    updated_at: int = 0

    def to_dict(self, *, now: int | None = None) -> dict[str, Any]:
        """返回含当前信任度的可序列化视图."""
        moment = self.updated_at if now is None else now
        return {
            "chunk_id": self.chunk_id,
            "user_id": self.user_id,
            "retrieved": self.retrieved,
            "confirmed": self.confirmed,
            "contradicted": self.contradicted,
            "verified": self.verified,
            "evicted": self.evicted,
            "first_revision": self.first_revision,
            "created_at": self.created_at,
            "last_used": self.last_used,
            "updated_at": self.updated_at,
            "trust": round(compute_trust(self, now=moment), 6),
            "state": trust_state(self),
        }


def base_trust(stat: MemoryStat) -> float:
    """按观测计数计算不做时间衰减的信任度."""
    raw = (
        BASE_TRUST
        + stat.confirmed * CONFIRMED_DELTA
        - stat.contradicted * CONTRADICTED_DELTA
        + stat.verified * VERIFIED_DELTA
    )
    return min(MAX_TRUST, max(MIN_TRUST, raw))


def compute_trust(
    stat: MemoryStat, *, now: int, half_life_days: float = DEFAULT_HALF_LIFE_DAYS
) -> float:
    """计算当前信任度: 观测计数决定基线, 距上次使用的时间做半衰期衰减.

    衰减以整日为粒度。半衰期是 30 天, 秒级抖动对排序没有实际意义, 却会让
    同一查询在跨秒时给出不同分数: 回放门禁就分不清策略改动与时钟漂移,
    使用者也无法复现上一次检索结果。因此同一天内信任度恒定, 跨天才衰减。
    """
    if half_life_days <= 0:
        return base_trust(stat)
    anchor = stat.last_used if stat.last_used is not None else stat.created_at
    age_days = float(max(0, (now - anchor) // int(SECONDS_PER_DAY)))
    decayed = base_trust(stat) * math.pow(0.5, age_days / half_life_days)
    return min(MAX_TRUST, max(MIN_TRUST, decayed))


def trust_state(stat: MemoryStat) -> str:
    """把观测计数归类成条目状态: 淘汰 > 争议 > 可信 > 中性.

    争议状态要求反驳不少于 ``DISPUTED_MIN_CONTRADICTIONS`` 且超过正向证据,
    因此一次误判只会压低排序乘子, 不会把条目踢出证据交付.
    """
    if stat.evicted:
        return STATE_EVICTED
    positive = stat.confirmed + stat.verified
    if stat.contradicted >= DISPUTED_MIN_CONTRADICTIONS and stat.contradicted > positive:
        return STATE_DISPUTED
    if positive:
        return STATE_TRUSTED
    return STATE_NEUTRAL


def trust_multiplier(trust: float, weight: float) -> float:
    """把信任度转成检索调分系数; 中性条目系数为 1."""
    if weight <= 0:
        return 1.0
    span = 1.0 - BASE_TRUST
    bounded = min(MAX_TRUST, max(MIN_TRUST, trust))
    return 1.0 + weight * (bounded - BASE_TRUST) / span
