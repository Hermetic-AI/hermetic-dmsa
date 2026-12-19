"""同一开发库内按用户整组配对，不能用于推断未见模板的效果。"""

from collections import defaultdict
from random import Random
from typing import Any

from dmsa.errors import ConfigError


def paired(rows: list[dict[str, Any]], arm: str, *, by_template: bool = False) -> dict[str, Any]:
    """保留同一用户下问题之间的关联，按用户有放回抽样。"""
    groups: dict[int, list[int]] = defaultdict(list)
    results: dict[tuple[int, int], dict[str, bool]] = defaultdict(dict)
    for row in rows:
        if row["arm"] not in {"control", arm} or not row["targets"]:
            continue
        cell = results[row["user"], row["case"]]
        if row["arm"] in cell:
            raise ConfigError("配对样本重复")
        cell[row["arm"]] = bool(set(row["targets"]) & set(row["delivery"][:1]))
    for (user, template), pair in results.items():
        if len(pair) != 2:
            raise ConfigError("配对缺少一组结果")
        groups[template if by_template else user].append(int(pair[arm]) - int(pair["control"]))
    if not groups:
        raise ConfigError("没有可比较的题目")
    rng = Random(1218)
    users = list(groups.values())
    samples = []
    for _ in range(2000):
        sample = rng.choices(users, k=len(users))
        samples.append(sum(map(sum, sample)) / sum(map(len, sample)))
    samples.sort()
    return {
        "templates" if by_template else "users": len(groups),
        "known": len(results),
        "rescued": sum(g.count(1) for g in users),
        "lost": sum(g.count(-1) for g in users),
        "delta": sum(map(sum, users)) / len(results),
        "interval95": [samples[49], samples[1949]],
    }
