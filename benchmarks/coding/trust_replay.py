"""信任调分权重的配对检索回放：换位率与默认值证据。

对 ``SearchPolicy.trust_weight`` 从默认 0.02 起步逐档配对回放：同一合成语料里
部分条目被确认、部分被反驳一次(状态保持中性, 只有排序乘子变化), 测量「信任
调整导致的换位率」(交付顺序发生改变的样本占比)、命中集变化、排序质量与交付
token(预算合规口径 token ±5%)。合成语料是自建最小对照, 只证明机制可判别,
不估计真实分布; 无真实语料换位净增支撑, ``trust_weight`` 默认值保持 0.02,
文档标注「需手动开启」。

用法::

    python -m benchmarks.coding.trust_replay [--out results/trust-replay-1208.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.gradient import RetrievalPolicy, gate, run_replay
from dmsa.gradient.replay_models import ReplayCase
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

BASELINE_WEIGHT = 0.02
CANDIDATES: tuple[float, ...] = (0.05, 0.1, 0.2, 0.5)
TAGS = ("a", "b")
TOKEN_TOLERANCE = 0.05
DECISION_REASON = (
    "合成自建语料只证明机制可判别, 无真实语料换位净增与人工标注支撑; "
    "trust_weight 默认值保持 0.02, 调用方按需手动开启更大权重"
)


def _chunk(memory: CodingMemory, scope: str, prefix: str) -> str:
    """按正文前缀定位切片稳定 ID。"""
    for row in memory.store.rows(scope):
        if str(row["text"]).startswith(prefix):
            return str(row["id"])
    raise DMSAError(f"chunk not found: {scope} {prefix!r}")


def build_corpus(memory: CodingMemory, tag: str) -> tuple[ReplayCase, ...]:
    """写入三条同题近邻切片并施加差异化信任观测, 返回配对回放样本。"""
    scope = f"tr-{tag}"
    memory.add(
        f"r-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", f"缓存键 生成规则 需要修复 {tag}"),
            SourceMessage(
                "assistant",
                f"缓存键 生成规则 gold 建议 revision 后缀方案 {tag}\n"
                f"```python path=src/cache_{tag}.py\n"
                f"def cache_key_{tag}():\n    return make_key()\n```\n",
            ),
            SourceMessage(
                "assistant",
                f"缓存键 生成规则 silver 建议时间戳后缀方案 {tag}\n"
                f"```python path=src/cache_{tag}.py\n"
                f"def build_key_{tag}():\n    return make_key()\n```\n",
            ),
            SourceMessage(
                "assistant",
                f"缓存键 生成规则 bronze 建议哈希后缀方案 {tag}\n"
                f"```python path=src/cache_{tag}.py\n"
                f"def hash_key_{tag}():\n    return make_key()\n```\n",
            ),
        ],
    )
    gold = _chunk(memory, scope, f"缓存键 生成规则 gold 建议 revision 后缀方案 {tag}")
    silver = _chunk(memory, scope, f"缓存键 生成规则 silver 建议时间戳后缀方案 {tag}")
    # 观测只动排序乘子不动状态: 确认抬分、单次反驳压分, 两者都不触发争议过滤。
    memory.governance.record_verdict(scope, [gold], confirmed=True)
    memory.governance.record_verdict(scope, [silver], contradicted=True)
    case = _case(f"trust-{tag}", scope, f"缓存键 生成规则 后缀 {tag}", (gold,), 3)
    return (case,)


def _case(
    case_id: str, scope: str, query: str, relevant: tuple[str, ...], top_k: int
) -> ReplayCase:
    return ReplayCase(case_id, scope, query, relevant, f"trust-{case_id}", top_k=top_k)


def measure(
    memory: CodingMemory, cases: tuple[ReplayCase, ...], weight: float
) -> dict[str, Any]:
    """在固定语料上对单档候选权重跑配对回放, 返回机器可读结论。"""
    baseline = SearchPolicy(trust_weight=BASELINE_WEIGHT)
    candidate = SearchPolicy(trust_weight=weight)
    report = run_replay(
        memory,
        RetrievalPolicy(baseline),
        RetrievalPolicy(candidate),
        cases,
        top_k=5,
        max_chars=baseline.max_chars,
        max_tokens=baseline.max_tokens,
        development_only=True,
    )
    delta = (report.tokens_after - report.tokens_before) / max(1, report.tokens_before)
    order_changes = sum(
        1
        for before, after in zip(report.before, report.after, strict=True)
        if before.retrieved_ids != after.retrieved_ids
    )
    hit_changes = sum(
        1
        for before, after in zip(report.before, report.after, strict=True)
        if set(before.retrieved_ids) != set(after.retrieved_ids)
    )
    gold_probe = _probe(memory, cases, weight)
    return {
        "candidate_weight": weight,
        "baseline_weight": BASELINE_WEIGHT,
        "cases": len(cases),
        "rank_swap_rate": round(order_changes / max(1, len(cases)), 4),
        "cases_with_order_change": order_changes,
        "hit_set_changed_cases": hit_changes,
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
        "confirmed_chunk_score_delta": gold_probe,
        "gate_version": report.gate_version,
        "gate_passed": bool(gate(report)),
        "report_hash": report.report_hash,
        "support": "synthetic_mechanism_only",
        "default_decision": "keep_0.02",
        "decision_reason": DECISION_REASON,
    }


def _probe(memory: CodingMemory, cases: tuple[ReplayCase, ...], weight: float) -> float:
    """测量确认条目在候选权重下相对默认权重的分数变化, 证明乘子可观测。"""
    deltas: list[float] = []
    for case in cases:
        before = {
            hit.id: hit.score
            for hit in memory.search(
                case.query, case.user_id, 8, SearchPolicy(trust_weight=BASELINE_WEIGHT)
            )
        }
        after = {
            hit.id: hit.score
            for hit in memory.search(case.query, case.user_id, 8, SearchPolicy(trust_weight=weight))
        }
        for chunk in case.relevant_ids:
            if chunk in before and chunk in after:
                deltas.append(after[chunk] - before[chunk])
    return round(sum(deltas) / len(deltas), 6) if deltas else 0.0


def run() -> dict[str, Any]:
    """逐档候选权重测量并汇总, 不改任何默认值、不改写既有结果。"""
    with tempfile.TemporaryDirectory() as raw:
        memory = CodingMemory(Path(raw) / "trust-replay.sqlite")
        try:
            cases = tuple(case for tag in TAGS for case in build_corpus(memory, tag))
            weights = {weight: measure(memory, cases, weight) for weight in CANDIDATES}
        finally:
            memory.close()
    swapped = [weight for weight, row in weights.items() if row["rank_swap_rate"] > 0]
    return {
        "schema_version": 1,
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "gate_version": "offline-rsi-gate-v3",
        "baseline_weight": BASELINE_WEIGHT,
        "token_tolerance": TOKEN_TOLERANCE,
        "weights": {str(weight): row for weight, row in weights.items()},
        "weights_with_rank_swap": swapped,
        "verdict": (
            "trust_weight 从 0.02 逐档配对回放: 调分乘子可观测, 换位率只在合成语料上测量; "
            "无真实语料换位净增支撑, 默认值保持 0.02, 文档标注「需手动开启」"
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
