r"""05E 影子实验的实测汇总: 把逐任务的结果按分子分母列成表.

「净纠错」= 没有提案时的误停与漏停之和, 减去有提案时的; 负数说明提案越帮越忙。基线
(没有提案) 与影子 (有提案) 共用同一份撤销脚本与同一份真值。
"""

from __future__ import annotations

import argparse
import math
import statistics
from collections import Counter
from typing import Any

ERRORS = ("false_stops", "missed_stops")
ACTIONS = ("shadow_only", "reject", "discard", "off")
PROBES = ("stale", "timeout")
SAMPLE_KEYS = ("kind", "action", "reason", "shadow", "reply")


def errors(rows: list[dict[str, Any]], side: str) -> dict[str, int]:
    """某一侧 (baseline / shadow) 在所有计分任务上的误停与漏停之和."""
    return {key: sum(int(row[side][key]) for row in rows) for key in ERRORS}


def total(row: dict[str, Any], side: str) -> int:
    """某一侧在一个任务上的误停与漏停之和."""
    return sum(int(row[side][key]) for key in ERRORS)


def spread(values: list[float]) -> dict[str, float]:
    """返回 (中位数, P95, 最大) 毫秒; 没有样本时全为零."""
    ordered = sorted(values)
    if not ordered:
        return {"p50": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "p50": round(statistics.median(ordered), 1),
        "p95": round(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)], 1),
        "max": round(ordered[-1], 1),
    }


def ratio(numerator: float, denominator: float) -> float | None:
    """按分子分母给出比例; 分母为零时没有定义, 返回空而不是 0."""
    return round(numerator / denominator, 4) if denominator else None


def count(rows: list[dict[str, Any]], key: str, value: Any) -> int:
    return sum(1 for row in rows if row[key] == value)


def summarize(
    rows: list[dict[str, Any]], calls: list[dict[str, Any]], transport_errors: int
) -> dict[str, Any]:
    """汇总处置、误停 / 漏停、波及、提案质量、token、冷热延迟、触发率与每净纠错成本."""
    judged = [row for row in rows if not row["probe"]]
    base, mine = errors(judged, "baseline"), errors(judged, "shadow")
    offered = Counter(label for row in judged for label in row["impact"])
    wanted = Counter(label for row in judged for label in row["wanted"])
    overlap = sum((offered & wanted).values())
    qualities = [row["quality"] for row in judged]
    net = sum(base.values()) - sum(mine.values())
    cold = [call for call in calls if call["cold"]]
    hot = [call for call in calls if not call["cold"]]
    tokens_in = sum(int(call["in_tokens"]) for call in calls)
    tokens_out = sum(int(call["out_tokens"]) for call in calls)
    seconds = sum(float(call["wall_ms"]) for call in calls) / 1000
    speed = [
        call["out_tokens"] / (call["eval_ms"] / 1000)
        for call in hot
        if call["eval_ms"] > 0 and call["out_tokens"] > 0
    ]

    def per_net(value: float) -> float | None:
        return round(value / net, 3) if net > 0 else None

    def walls(items: list[dict[str, Any]], key: str = "wall_ms") -> list[float]:
        return [float(call[key]) for call in items]

    def cited(items: list[dict[str, Any]], hit: str, out_of: str) -> float | None:
        """按真值的分母给出比例 (漏掉几组 / 共几组, 引对几份 / 共几份)."""
        hits = sum(int(item[hit]) for item in items)
        return ratio(hits, sum(int(item[out_of]) for item in items))

    fired = len(calls) + transport_errors
    return {
        "tasks": len(rows),
        "judged": len(judged),
        "probes": {name: count(rows, "probe", name) for name in PROBES},
        "actions": {action: count(rows, "action", action) for action in ACTIONS},
        "reasons": dict(Counter(row["reason"] for row in rows)),
        "transport_errors": transport_errors,
        "steps": sum(len(row["conclusion"]) for row in judged),
        "baseline": base,
        "shadow": mine,
        "net_corrections": net,
        "improved": sum(1 for row in judged if total(row, "shadow") < total(row, "baseline")),
        "worsened": sum(1 for row in judged if total(row, "shadow") > total(row, "baseline")),
        "offered": sum(offered.values()),
        "wanted": sum(wanted.values()),
        "impact_overlap": overlap,
        "precision": ratio(overlap, sum(offered.values())),
        "recall": ratio(overlap, sum(wanted.values())),
        "drift": sum(int(row["drift"]) for row in rows),
        "history_diff": sum(int(row["history_diff"]) for row in rows),
        "formal_changed": sum(int(row["formal_changed"]) for row in rows),
        "quality": {
            "exact": ratio(sum(int(item["exact"]) for item in qualities), len(judged)),
            "missed": cited(qualities, "missed", "groups"),
            "extra": sum(int(item["extra"]) for item in qualities),
            "cited": cited(qualities, "cited", "evidence"),
            "noise": sum(int(item["noise"]) for item in qualities),
        },
        "trigger": {"decision_lines": len(rows), "calls": fired, "rate": ratio(fired, len(rows))},
        "tokens": {"in": tokens_in, "out": tokens_out},
        "latency_ms": {
            "cold": spread(walls(cold)),
            "hot": spread(walls(hot)),
            "hot_within_default_timeout": ratio(
                sum(1 for call in hot if float(call["wall_ms"]) <= 5000), len(hot)
            ),
            "cold_load": spread(walls(cold, "load_ms")),
            "hot_prompt_eval": spread(walls(hot, "prompt_ms")),
            "hot_eval": spread(walls(hot, "eval_ms")),
            "hot_tokens_per_second": round(statistics.median(speed), 1) if speed else None,
        },
        "cost": {
            "money": "0 元 (本机推理, 不访问付费接口)",
            "wall_seconds": round(seconds, 1),
            "per_net_correction": {
                "wall_seconds": per_net(seconds),
                "tokens": per_net(tokens_in + tokens_out),
            },
        },
    }


def samples(rows: list[dict[str, Any]], limit: int = 12) -> list[dict[str, Any]]:
    """错误样本: 被拒绝、被丢弃 (探测除外) 或引入了新错误的任务."""
    picked = [
        row
        for row in rows
        if not row["probe"]
        and (row["action"] != "shadow_only" or total(row, "shadow") > total(row, "baseline"))
    ]
    return [{key: row[key] for key in SAMPLE_KEYS} for row in picked[:limit]]


def table(summary: dict[str, Any]) -> list[str]:
    """处置与效果两张表."""
    actions, probes = summary["actions"], summary["probes"]
    base, mine = summary["baseline"], summary["shadow"]
    return [
        "### 处置 (分子 / 分母)\n",
        "| 合法 (只进影子记录) | 拒绝 | 丢弃 | 探测: 迟到 / 超时 | 计分任务 / 步数 |",
        "| ---: | ---: | ---: | ---: | ---: |",
        f"| {actions['shadow_only']} | {actions['reject']} | {actions['discard']} "
        f"| {probes['stale']} / {probes['timeout']} | {summary['judged']} / {summary['steps']} |\n",
        "拒绝与丢弃的原因: "
        + "; ".join(f"`{reason}` × {times}" for reason, times in summary["reasons"].items())
        + "\n",
        "### 效果 (误停 / 漏停, 真值只在评测端)\n",
        "| | 误停 | 漏停 | 合计 |\n| --- | ---: | ---: | ---: |",
        *(
            f"| {name} | {side['false_stops']} | {side['missed_stops']} | {sum(side.values())} |"
            for name, side in (("基线 (没有提案)", base), ("影子 (有提案)", mine))
        ),
        f"净纠错 {summary['net_corrections']} (变好 {summary['improved']} / 变差 "
        f"{summary['worsened']} / 共 {summary['judged']}); 波及精确率 {summary['precision']} · "
        f"召回 {summary['recall']} (命中 {summary['impact_overlap']} / 提名 {summary['offered']} / "
        f"应有 {summary['wanted']}); 副本与全量重算差异 {summary['drift']}, 回看历史差异 "
        f"{summary['history_diff']}, 正式表被改动 {summary['formal_changed']} 次\n",
    ]


def markdown(report: dict[str, Any], args: argparse.Namespace) -> str:
    """把汇总排成 Markdown 表 (与 JSON 报告同一份数字)."""
    summary = report["summary"]
    latency, quality = summary["latency_ms"], summary["quality"]
    tokens, cost = summary["tokens"], summary["cost"]
    lines = [
        f"## 05E 影子实验实测: {report['fingerprint']['model']} ({summary['tasks']} 个合成任务)\n",
        f"模型指纹 `{report['fingerprint']['digest'][:16]}` · 提示 `{report['prompt_version']}` · "
        f"协议 `{report['protocol']}` · 推理端 {report['fingerprint']['server']}\n",
        *table(summary),
        "### 提案质量\n",
        f"依据组完全命中 {quality['exact']}; 漏掉的真依据组 {quality['missed']}; 掺入的无关前提 "
        f"{quality['extra']}; 原件引用 {quality['cited']}, 引用了干扰原件 {quality['noise']} 次\n",
        "### 延迟、token 与成本\n",
        "| | P50 毫秒 | P95 毫秒 | 最大毫秒 |\n| --- | ---: | ---: | ---: |",
    ]
    for name, label in (("cold", "冷启动 (含加载)"), ("hot", "热调用")):
        cell = latency[name]
        lines.append(f"| {label} | {cell['p50']} | {cell['p95']} | {cell['max']} |")
    per_net = cost["per_net_correction"]
    lines += [
        f"\n热调用在默认 5 秒超时内的比例: {latency['hot_within_default_timeout']}; 生成速度 "
        f"{latency['hot_tokens_per_second']} token/秒; 触发率 {summary['trigger']['rate']} "
        f"({summary['trigger']['calls']} 次调用 / {summary['trigger']['decision_lines']} 句决定)\n",
        f"输入 token {tokens['in']}, 输出 token {tokens['out']}; 费用 {cost['money']}; 模型墙钟 "
        f"{cost['wall_seconds']} 秒; 每净纠错 {per_net['wall_seconds']} 秒 / "
        f"{per_net['tokens']} token\n",
        f"等待回包的超时设为 {args.timeout_s} 秒 (`--timeout-s`)\n",
        "合成任务, 本地代理指标; official_score: null\n",
    ]
    if summary["transport_errors"]:
        lines.append(f"传输失败 {summary['transport_errors']} 次\n")
    return "\n".join(lines)


__all__ = ["errors", "markdown", "samples", "summarize", "total"]
