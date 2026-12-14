"""Lineage 通道的配对检索回放: 在含经验更新的语料上比较默认策略与 lineage 策略.

与 ``lineage_ablation`` 的分工: 那里只测"取代标记能否送达 Agent"; 这里用项目
自带的 ``run_replay`` + ``offline-rsi-gate-v3`` 做配对检索, 在同一语料上回答:

    lineage 通道在"不改变检索质量"的前提下, 是否送达了取代信息, 且 provenance 正确?

语料复现真实取代语义(与 kernel 写入管线一致): 早期补丁通过验证 → 同一补丁出现
失败验证(旧卡被判取代)→ 最终修复通过并生成新卡。报告的指标分组呈现, 不混为一谈:

  * 检索质量(recall / NDCG / token): 冻结语料上的配对回放;
  * 透明度(取代信息送达率 / provenance 正确性): 由 ``transparency_scorer`` 逐例
    测量, 门禁 v3 把它们纳入接受条件。

无任何回退且送达率严格改善时, 门禁接受 lineage 自动晋升, 并允许为标记文本支付
额外 token; 透明度无改善时 gate 仍会拒绝自动激活。

用法::

    python -m benchmarks.coding.lineage_replay [--out results/lineage-replay-gate-v3.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.coding.dataset import load_manifest, task_objects
from dmsa.gradient import (
    ReplayCase,
    RetrievalPolicy,
    TransparencyScorer,
    gate,
    run_replay,
)
from dmsa.memory import CodingMemory, SearchHit, SearchPolicy, SourceMessage
from dmsa.memory.coding.episodes import SUPERSEDED_OUTCOME

DEFAULT_MANIFEST = Path("benchmarks/coding/fixtures/mini.json")
TOP_K = 5
BASELINE = SearchPolicy()
CANDIDATE = SearchPolicy(lineage_window=1)


def _turns(task_id: str) -> tuple[tuple[SourceMessage, ...], tuple[SourceMessage, ...]]:
    """构造三事件取代语义: 早期方案通过→同补丁失败→最终修复通过。"""
    early = (
        SourceMessage("user", f"{task_id}: 早期实现有问题, 需要修复。"),
        SourceMessage(
            "assistant",
            f"早期方案: 先用简化实现。\n"
            f"```python path=src/{task_id}.py\n"
            f"def handle():\n    return SIMPLE_VALUE\n"
            f"```\n验证: pytest tests/test_{task_id}.py -q: 1 passed",
        ),
    )
    final = (
        SourceMessage(
            "assistant",
            f"复核: 早期实现并发下失败。\n" f"验证: pytest tests/test_{task_id}.py -q: 1 failed",
        ),
        SourceMessage(
            "assistant",
            f"最终方案: 加入版本比较。\n"
            f"```python path=src/{task_id}.py\n"
            f"def handle():\n    return check_version()\n"
            f"```\n验证: pytest tests/test_{task_id}.py -q: 1 passed",
        ),
    )
    return early, final


def _build_cases(
    memory: CodingMemory, tasks: tuple[Any, ...]
) -> tuple[tuple[ReplayCase, ...], dict[str, dict[str, str]]]:
    """写入三事件语料, 返回回放用例与每例的命中真相表。"""
    cases: list[ReplayCase] = []
    truth: dict[str, dict[str, str]] = {}
    for task in tasks:
        scope = f"lineage-{task.id}"
        early, final = _turns(task.id)
        memory.add(f"{task.id}-r1", scope, task.id, list(early))
        memory.add(f"{task.id}-r2", scope, task.id, list(final))
        rows = [row for row in memory.store.rows(scope) if row["role"] == "episode"]
        states = {
            str(row["id"]): (
                "superseded" if str(row["outcome"]) == SUPERSEDED_OUTCOME else "active"
            )
            for row in rows
        }
        active = tuple(key for key, state in states.items() if state == "active")
        if len(rows) != 2 or len(active) != 1:
            # 语料构造失败时跳过, 不把不完整样本喂给门禁。
            continue
        cases.append(ReplayCase(task.id, scope, task.query, active, "two-round-update"))
        truth[task.id] = states
    return tuple(cases), truth


def _transparency(truth: dict[str, dict[str, str]]) -> TransparencyScorer:
    """构造透明度评分器: 取代信息送达率与 provenance 正确性。"""

    def score(case: ReplayCase, hits: Sequence[SearchHit]) -> tuple[float | None, float | None]:
        delivered = 1.0 if any("[supersedes " in hit.content for hit in hits) else 0.0
        graded = []
        for hit in hits:
            state = truth.get(case.case_id, {}).get(hit.id)
            if state is None:
                continue
            marked = "[superseded by " in hit.content
            graded.append(1.0 if (state == "superseded") == marked else 0.0)
        provenance = sum(graded) / len(graded) if graded else 1.0
        return delivered, provenance

    return score


def run(manifest_path: Path) -> dict[str, Any]:
    """在临时库上执行配对回放, 返回机器可读的结论。"""
    tasks = task_objects(load_manifest(manifest_path))
    with tempfile.TemporaryDirectory() as raw:
        memory = CodingMemory(Path(raw) / "lineage-replay.sqlite")
        try:
            cases, truth = _build_cases(memory, tasks)
            if not cases:
                return {"error": "no valid replay case could be constructed"}
            report = run_replay(
                memory,
                RetrievalPolicy(BASELINE),
                RetrievalPolicy(CANDIDATE),
                cases,
                top_k=TOP_K,
                max_chars=BASELINE.max_chars,
                max_tokens=BASELINE.max_tokens,
                development_only=True,
                transparency_scorer=_transparency(truth),
            )
        finally:
            memory.close()
    accepted = gate(report)
    return {
        "schema_version": 1,
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "cases": len(cases),
        "gate_version": report.gate_version,
        "gate_passed": accepted,
        "retrieval_quality": {
            "default": {
                "mean_recall": report.mean_recall_before,
                "mean_ndcg": report.mean_ndcg_before,
            },
            "lineage": {
                "mean_recall": report.mean_recall_after,
                "mean_ndcg": report.mean_ndcg_after,
            },
            "report_hash": report.report_hash,
        },
        "supersession_visibility": {
            "default": report.mean_supersession_before,
            "lineage": report.mean_supersession_after,
        },
        "provenance_accuracy": {
            "default": report.mean_provenance_before,
            "lineage": report.mean_provenance_after,
        },
        "verdict": (
            "lineage 以取代信息送达率严格改善且无任何回退, 门禁 v3 接受自动晋升"
            if accepted
            else "lineage 未产生可接受的严格改善, 门禁拒绝自动激活; 其余价值可由调用方显式开启"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    """打印结论, 可选写入 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    payload = json.dumps(run(args.manifest), ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
