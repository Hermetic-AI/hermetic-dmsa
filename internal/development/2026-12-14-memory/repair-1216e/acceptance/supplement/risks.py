"""在冻结裁判输出上按实际标注统计跨版本风险和完整引用变化。"""

from __future__ import annotations

from empty_points import Json, Points

Coord = tuple[str, ...]
Index = dict[str, set[Coord]]


def index(points: Points) -> Index:
    """收集逐点事件集合，历史与现行视图分开统计。"""
    return {
        "all": set(points),
        "empty": {k for k, p in points.items() if p["empty"]},
        "history": {k for k, p in points.items() if p["view"] == "historical"},
        "history_ok": {
            k
            for k, p in points.items()
            if p["view"] == "historical" and p["verdict"] in ("pass", "empty_allowed")
        },
        "historical_stale": {
            k for k, p in points.items() if p["view"] == "historical" and p["stale_leaks"]
        },
        "current_stale": {
            k for k, p in points.items() if p["view"] == "current" and p["stale_leaks"]
        },
        "foreign_hit": {k for k, p in points.items() if p["foreign_leaks"]},
        "scope_hit": {k for k, p in points.items() if p["scope_violations"]},
        "limit_ok": {k for k, p in points.items() if p["limit_total"] and not p["limit_missing"]},
        "complete": {
            k
            for k, p in points.items()
            if p["limit_total"]
            and not p["missing_groups"]
            and not p["limit_missing"]
            and p["verdict"] == "pass"
            and p["cited"]
        },
        **{
            name: {k for k, p in points.items() if p["annotation"][name]}
            for name in ("foreign", "scope", "limit", "stale")
        },
    }


def transitions(before: Index, after: Index) -> Json:
    """记录新增和消失，空数组变化另列方向分母。"""
    assert before["all"] == after["all"]
    changes: Json = {}
    for label in (
        "empty",
        "history_ok",
        "historical_stale",
        "current_stale",
        "foreign_hit",
        "scope_hit",
        "limit_ok",
        "complete",
    ):
        a, b = before[label], after[label]
        changes[label] = {
            "added": sorted(b - a),
            "removed": sorted(a - b),
            "before": len(a),
            "after": len(b),
        }
    changes["empty"].update(
        nonempty_n=len(before["all"] - before["empty"]), empty_n=len(before["empty"])
    )
    return changes


def audit(
    by_job: dict[str, Points], result: Json, common: set[Coord], arms: tuple[str, ...]
) -> Json:
    """从每组实际记录取分母，并与主报告交叉核对。"""
    groups: Json = {}
    direct: Json = {}
    matched: Json = {}
    sets = {job: index(points) for job, points in by_job.items()}
    for job, s in sets.items():
        measures = result["arms"][job]["measures"]
        hist = s["history"]
        assert hist <= s["all"]
        assert len(s["foreign_hit"]) == measures["foreign_leak_rate"][0]
        assert len(s["scope_hit"]) == measures["scope_violation_rate"][0]
        assert len(s["current_stale"] | s["historical_stale"]) == measures["stale_leak_rate"][0]
        assert [len(s["history_ok"]), len(hist)] == measures["history_probe_pass_rate"][:2]
        assert [len(s["limit_ok"]), len(s["limit"])] == measures["limit_condition_retention_rate"][
            :2
        ]
        groups[job] = {
            "history": [len(s["history_ok"]), len(hist)],
            "historical_stale": [len(s["historical_stale"]), len(hist & s["stale"])],
            "current_stale": [len(s["current_stale"]), len(s["stale"] - hist)],
            "all_stale": [len(s["current_stale"] | s["historical_stale"]), len(s["all"])],
            "foreign": [len(s["foreign_hit"]), len(s["foreign"])],
            "scope": [len(s["scope_hit"]), len(s["scope"])],
            "limit": [len(s["limit_ok"]), len(s["limit"])],
            "complete": [len(s["complete"]), len(s["limit"])],
            "verbatim": measures["verbatim_source_rate"][:2],
            "range": measures["source_span_accuracy_rate"][:2],
        }
        for k, p in by_job[job].items():
            assert p["annotation"] == by_job["old_baseline"][k]["annotation"]
    for arm in arms:
        before, after = sets["old_" + arm], sets["new_" + arm]
        direct[arm] = transitions(before, after)
        a, b = common & before["empty"], common & after["empty"]
        matched[arm] = {
            "n": len(common),
            "new": sorted(b - a),
            "persistent": sorted(a & b),
            "restored_nonempty": sorted(a - b),
        }
    for v in ("old", "new"):
        direct[v + "_full_vs_core"] = transitions(sets[v + "_core_01_05"], sets[v + "_full"])
    if result["smoke"]:
        for arm in arms:
            assert sets["old_" + arm] == sets["new_" + arm]
    return {"by_job": groups, "changes": direct, "shared_core_empty": matched}


def render(data: Json) -> list[str]:
    """按实际标注分母显示，零分母表示未测。"""
    rows = [
        "",
        "## 视图、授权与完整引用",
        "",
        "历史正确分母为历史点。历史和现行混入只看对应视图标有禁值的点，"
        "全体混入按全部点。越权、跨域按各自禁项点。限制与完整按限制语点，"
        "完整另要求必要组、判定及每条引用均合格。逐字按命中，区间按可查命中。",
        "",
        "|组|历史正确|历史混入|现行混入|全体混入|越权|跨域|限制|完整|逐字|区间|",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for job, metrics in data["by_job"].items():
        cells = [f"{a}/{b}" if b else "未测" for a, b in metrics.values()]
        rows.append("|" + job + "|" + "|".join(cells) + "|")
    rows += [
        "",
        "## 变化方向与点数",
        "",
        "逐项为新增/消失。变空只看数组，分母依次为参照非空/参照空。"
        "明细含共同核心正确点上的持续空、新变空、恢复非空。",
        "",
        "|对照|变空/恢复|非空/空分母|历史混入|现行混入|越权|跨域|完整引用|",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, d in data["changes"].items():
        cells = [
            f"{len(d[k]['added'])}/{len(d[k]['removed'])}"
            for k in (
                "empty",
                "historical_stale",
                "current_stale",
                "foreign_hit",
                "scope_hit",
                "complete",
            )
        ]
        cells.insert(1, f"{d['empty']['nonempty_n']}/{d['empty']['empty_n']}")
        rows.append("|" + name + "|" + "|".join(cells) + "|")
    return rows
