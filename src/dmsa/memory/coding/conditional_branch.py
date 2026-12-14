"""条件化冲突分支: 同条件互斥才冲突, 不同条件生成并存分支.

确定性零依赖口径: 条件只来自验证消息里的显式观测行(``metric=... actual=...
expected=... <cond>=...`` 或口述条件句), 复用 kernel.observations 的同套抽取器,
不做语义推断. 同一补丁下, 失败判定只失效同条件的有效版本; 新卡只从同条件的
已关闭前驱接 SUPERSEDED_BY. 不同条件的卡并存为分支, 同键异值视为条件歧义,
回退无条件语义.
"""

from __future__ import annotations

import sqlite3

from dmsa.memory.kernel.observations import parse_observations


def event_conditions(text: str) -> tuple[tuple[str, str], ...]:
    """抽取验证消息的显式条件集合, 排序去重后返回.

    同一条件键出现两个不同取值时视为歧义声明, 返回空(无条件),
    由调用方回退到无条件互斥语义.
    """
    seen: dict[str, str] = {}
    for line in text.splitlines():
        for observation in parse_observations(line):
            for key, value in observation.conditions:
                if key in seen and seen[key] != value:
                    return ()
                seen[key] = value
    return tuple(sorted(seen.items()))


def active_branches(db: sqlite3.Connection, user_id: str, patch_key: str) -> dict[str, str]:
    """同一补丁下各条件分支的有效经验卡: 条件键 → 卡 ID."""
    rows = db.execute(
        "SELECT cond, card FROM episode_versions WHERE user_id=? AND patch_key=? "
        "AND closed IS NULL ORDER BY cond",
        (user_id, patch_key),
    ).fetchall()
    return {str(row["cond"]): str(row["card"]) for row in rows}
