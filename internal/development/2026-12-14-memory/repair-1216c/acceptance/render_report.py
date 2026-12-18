"""将独立验收汇总转换为便于逐项核查的中文报告。"""

from __future__ import annotations

from typing import Any

from accept import ARMS, JOBS, Json
from paired import PRIORITY, contrasts


def ratio(values: list[Any]) -> str:
    """把分母为零的指标明确列作未测。"""
    return f"{values[0]}/{values[1]}" if values[1] else "未测"


def title(job: str) -> str:
    """紧凑显示版本和开关组合。"""
    version, arm = job.split("_", 1)
    return ("新" if version == "new" else "旧") + " " + arm


def table(columns: list[str], rows: list[list[str]]) -> list[str]:
    """将等长单元格组成标准 Markdown 表格。"""
    assert all(len(row) == len(columns) for row in rows)
    return ["| " + " | ".join(row) + " |" for row in [columns, ["---"] * len(columns), *rows]]


def summary(data: Json) -> list[str]:
    """列出优先和补充比较，保留不可比提示。"""
    lines = []
    for heading, pairs in (
        ("优先比较", PRIORITY),
        ("补充比较", [c for c in contrasts() if c not in PRIORITY]),
    ):
        lines += ["", f"## {heading}", ""]
        rows = []
        for alt, ref in pairs:
            c = data["comparisons"][f"{alt}_vs_{ref}"]
            name = f"{title(alt)} − {title(ref)}"
            if not c["comparable"]:
                rows.append([name, "不可比", "—", "—", "—", "—"])
                continue
            low, high = c["ci95"]
            leave = c["leave_one_out"].values()
            rows.append(
                [
                    name,
                    f"{100 * c['delta']:+.2f}",
                    f"[{100 * low:+.2f}, {100 * high:+.2f}]",
                    f"{c['wins']}/{c['losses']}/{c['ties']}",
                    f"{100 * min(leave):+.2f} 至 {100 * max(leave):+.2f}",
                    f"{c['changed_searches']}/{c['compared_searches']}",
                ]
            )
        headings = ["候选 − 参照", "差值", "95% 区间", "胜/负/平", "删一族差值", "响应变化"]
        lines += table(headings, rows)
    return lines


def groups(data: Json) -> list[str]:
    """展示每组整对正确率和漏答结构。"""
    rows, safety, issues = [], [], []
    for job, arm in data["arms"].items():
        m = arm["measures"]
        rows.append(
            [
                title(job),
                f"{arm['passed']}/{arm['total']}",
                f"{arm['macro']:.2%}",
                ratio(arm["required_missing"]),
                ratio(arm["required_none"]),
                ratio(arm["required_empty"]),
                ratio(arm["missing_groups"]),
            ]
        )
        safety.append(
            [
                title(job),
                ratio(m["history_probe_pass_rate"]),
                ratio(m["foreign_leak_rate"]),
                ratio(m["scope_violation_rate"]),
                ratio(m["stale_leak_rate"]),
                ratio(m["limit_condition_retention_rate"]),
                f"{m['context_chars_per_search'][2]:.1f}",
            ]
        )
        issues.append(
            [
                title(job),
                ratio(m["invalid_case_rate"]),
                ratio(m["missing_rate"]),
                ratio(m["error_rate"]),
                ratio(m["pending_rate"]),
                ratio(m["operation_error_rate"]),
            ]
        )
    sample = data["arms"]["old_baseline"]
    marked = [sample[f"{k}_marked"] for k in ("foreign", "scope", "stale")]
    lines = [
        "",
        "## 整对通过与必要证据",
        "",
        "缺任一组、全缺、空返回均以有必要组的检索点为分母，三类可重叠。缺组数以必要组总数为分母。",
        "",
    ]
    lines += table(["配置", "通过", "族均", "缺任一组", "全缺", "空返回", "缺组数"], rows)
    lines += [
        "",
        "## 历史、权限与限制词",
        "",
        f"全体检索点中，标有越权、跨域、旧值禁项的点数分别为 {marked[0]}、"
        f"{marked[1]}、{marked[2]}。下表这三项以全体检索点为分母。"
        "历史正确与限制词全保留分别以历史视图、有限制词的点数为分母。"
        "字符数按单次检索计，包含来源头。",
        "",
    ]
    lines += table(["配置", "历史正确", "越权", "跨域", "旧值混入", "限制词全保留", "字符"], safety)
    lines += ["", "## 完整性", ""]
    lines += table(["配置", "无效题", "缺失点", "错误点", "未决点", "操作失败"], issues)
    return lines


def families(data: Json) -> list[str]:
    """分版列每族成绩及优先对照的逐族胜负平。"""
    lines = ["", "## 逐族通过对数", ""]
    for version, label in (("old", "旧"), ("new", "新")):
        rows = []
        for family, count in data["family_sizes"].items():
            values = [data["arms"][f"{version}_{arm}"]["family_passed"][family] for arm in ARMS]
            rows.append([family, str(count), *map(str, values)])
        lines += [*table([f"{label}版题族", "分母", *ARMS], rows), ""]
    lines += ["## 优先比较逐族胜负平", "", "列序与上文优先比较一致。", ""]
    rows = []
    for family in data["families"]:
        cells = []
        for alt, ref in PRIORITY:
            c = data["comparisons"][f"{alt}_vs_{ref}"]
            cells.append(
                "/".join(map(str, c["per_family_wlt"][family])) if c["comparable"] else "不可比"
            )
        rows.append([family, *cells])
    return lines + table(
        ["题族", "全开", "核心", "02 对核心", "03 对核心", "02 新旧", "03 新旧"], rows
    )


def render(data: Json) -> str:
    """生成可由原始归档精确重建的独立验收报告。"""
    sample = data["arms"]["old_baseline"]
    count = sample["total"]
    groups_count = len(data["families"])
    total = sum(v["databases"] for v in data["arms"].values())
    complete = sum(not a["measures"]["run_incomplete"][0] for a in data["arms"].values())
    status = (
        "公开 V2 预演。新、旧均使用原版，同配置逐操作响应摘要和整对判定一致。"
        if data["smoke"]
        else "冻结新题独立验收。旧为 M5 verified，新为本次修复快照。"
    )
    lines = [
        "# 双接口独立验收",
        "",
        status,
        "",
        f"{groups_count} 族共 {count} 对，{len(JOBS)} 组重复使用同一题单，"
        f"共 {total} 个单侧空库。所有归档复算一致，完整组 {complete}/{len(JOBS)}。"
        "本地代理指标，官方分留空（official_score: null）。",
        "",
        "每族先算整对通过率，再等权平均。差值和区间以百分点计。胜指改对，负指改错。"
        "以整族为单位配对重采样 10,000 次，种子 20261216。"
        "响应变化统计检索点的响应摘要变动，分母为可比检索点数。",
        *summary(data),
        *groups(data),
        *families(data),
        "",
        "## 解读边界",
        "",
        "同族变体相关。区间含零时，未能确认稳定改善。"
        "本批未命中禁值也不能推断其他输入无越权。并发耗时不用于性能判断。"
        "同一题单的开关对照不能单独证明模块在等预算下的因果收益，"
        "也不代表真实模型作答效果或线上性能。",
        "",
        "逐题改对、改错与全部比较见 [results.json](results.json)。"
        "输入和版本摘要、环境见 [manifest.json](manifest.json)。",
        "",
    ]
    return "\n".join(lines)
