"""七个 SearchPolicy 开关的配对检索回放：逐开关合成语料、单变量对照、默认值证据。

对 ``relation_window`` / ``verification_weight`` / ``observation_weight`` /
``slot_packing`` / ``history_chain`` / ``applicability`` / ``lineage_window`` 逐个
构造最小合成语料，只切换一个开关跑 ``run_replay`` + ``offline-rsi-gate-v3`` 配对
检索回放，测量命中集净增、排序质量、交付 token 变化（预算合规口径 token ±5%）与
门禁裁决。合成语料是自建最小对照，只证明机制可判别，不估计真实分布；无真实语料
净增支撑的开关不改全局默认值，文档逐处标注「需手动开启」。

用法::

    python -m benchmarks.coding.switch_replay [--out results/switch-replay-1208.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.switch_corpus import BUILDERS, TAGS
from dmsa.gradient import RetrievalPolicy, gate, run_replay
from dmsa.memory import CodingMemory, SearchPolicy

VALUES: dict[str, int | float] = {
    "relation_window": 3,
    "verification_weight": 1.0,
    "observation_weight": 1.0,
    "slot_packing": 1,
    "history_chain": 2,
    "applicability": 1,
    "lineage_window": 1,
}
TOKEN_TOLERANCE = 0.05
DECISION_REASON = (
    "合成自建语料只证明机制可判别, 无真实语料配对净增与人工标注支撑; "
    "默认值保持 0, 调用方按需手动开启"
)


def measure(name: str) -> dict[str, Any]:
    """在两个独立合成语料上对单个开关跑配对回放, 返回机器可读结论。"""
    value = VALUES[name]
    builder = BUILDERS[name]
    baseline = SearchPolicy()
    candidate = SearchPolicy(**{name: value})
    with tempfile.TemporaryDirectory() as raw:
        memory = CodingMemory(Path(raw) / "switch-replay.sqlite")
        try:
            fixtures = [builder(memory, tag) for tag in TAGS]
            cases = tuple(case for fixture in fixtures for case in fixture.cases)
            scorer = fixtures[0].scorer
            report = run_replay(
                memory,
                RetrievalPolicy(baseline),
                RetrievalPolicy(candidate),
                cases,
                top_k=5,
                max_chars=baseline.max_chars,
                max_tokens=baseline.max_tokens,
                development_only=True,
                transparency_scorer=scorer,
            )
        finally:
            memory.close()
    delta = (report.tokens_after - report.tokens_before) / max(1, report.tokens_before)
    row: dict[str, Any] = {
        "value": value,
        "cases": len(cases),
        "mean_recall": {
            "default": report.mean_recall_before,
            "enabled": report.mean_recall_after,
        },
        "mean_ndcg": {
            "default": report.mean_ndcg_before,
            "enabled": report.mean_ndcg_after,
        },
        "tokens": {
            "default": report.tokens_before,
            "enabled": report.tokens_after,
            "delta_ratio": round(delta, 4),
        },
        "budget_compliant": abs(delta) <= TOKEN_TOLERANCE,
        "hit_sets_changed": any(
            before.retrieved_ids != after.retrieved_ids
            for before, after in zip(report.before, report.after, strict=True)
        ),
        "gate_version": report.gate_version,
        "gate_passed": bool(gate(report)),
        "report_hash": report.report_hash,
        "mechanism": [fixture.mechanism for fixture in fixtures],
        "support": "synthetic_mechanism_only",
        "default_decision": "keep_manual",
        "decision_reason": DECISION_REASON,
    }
    if scorer is not None:
        row["supersession_delivery"] = {
            "default": report.mean_supersession_before,
            "enabled": report.mean_supersession_after,
        }
        row["provenance_accuracy"] = {
            "default": report.mean_provenance_before,
            "enabled": report.mean_provenance_after,
        }
    return row


def run() -> dict[str, Any]:
    """逐开关测量并汇总, 不改任何默认值、不改写既有结果。"""
    switches = {name: measure(name) for name in VALUES}
    improved = [
        name
        for name, row in switches.items()
        if row["mean_recall"]["enabled"] > row["mean_recall"]["default"]
        or row["mean_ndcg"]["enabled"] > row["mean_ndcg"]["default"]
        or row.get("supersession_delivery", {}).get("enabled", 0)
        > row.get("supersession_delivery", {}).get("default", 0)
    ]
    return {
        "schema_version": 1,
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "gate_version": "offline-rsi-gate-v3",
        "token_tolerance": TOKEN_TOLERANCE,
        "switches": switches,
        "synthetic_net_gain_switches": improved,
        "verdict": (
            "七个开关逐个合成语料配对回放: 机制均可观测, 但均为自建最小对照, "
            "只证明机制可判别; 无真实语料净增支撑, 默认值保持 0, 文档逐处标注「需手动开启」"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    """打印结论, 可选写入 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    payload = json.dumps(run(), ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
