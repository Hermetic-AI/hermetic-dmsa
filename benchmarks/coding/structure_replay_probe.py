"""AST 结构关系对检索质量影响的消融探针（第 17 项剩余半程）。

复用真实历史语料（冻结计划的真实提交历史轮次，查询 = 真实提交标题，金标 =
相关轮次切片），同库先测「AST 结构边在场」，再删除 ``code_structure`` 写入的
calls/flows/imports 三类 ``code_relations`` 边复测，得到 AST 关系的检索侧边际
影响。两种检索策略（默认 / `relation_window=3`）交叉测量：默认策略不消费关系
扩展，预期零差异；关系扩展开启时的差异才是 AST 边的实际贡献。`official_score`
恒为 null，测的是检索侧代理指标，不是解题器任务净增。

用法::

    python -m benchmarks.coding.structure_replay_probe --plan independent-plan.json ...
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.switch_replay_real import TOP_K, load_items, publish
from dmsa.errors import DMSAError
from dmsa.gradient.replay_models import CaseResult
from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.code_structure import REL_TYPES

POLICIES: dict[str, dict[str, Any]] = {
    "default": {},
    "relation_window": {"relation_window": 3},
}
STRUCTURE_REL_TYPES = tuple(REL_TYPES.values())


def _score(
    memory: CodingMemory,
    cases: tuple[Any, ...],
    policy: SearchPolicy,
) -> tuple[dict[str, float], list[tuple[str, float, float]]]:
    """对全部样本跑检索, 返回均值与逐例 (case_id, 前态分数, 后态分数)。"""
    recalls: list[float] = []
    ndcgs: list[float] = []
    per_case: list[tuple[str, float, float]] = []
    for case in cases:
        scope = case.user_id.partition("#")[0]
        hits = memory.search(case.query, scope, TOP_K, policy)
        result = CaseResult(
            case_id=case.case_id,
            retrieved_ids=tuple(hit.id for hit in hits),
            relevant_ids=case.relevant_ids,
            slice=case.slice,
        )
        recalls.append(result.recall)
        ndcgs.append(result.ndcg)
        per_case.append((case.case_id, result.recall, result.ndcg))
    means = {
        "recall": round(sum(recalls) / len(recalls), 4),
        "ndcg": round(sum(ndcgs) / len(ndcgs), 4),
    }
    return means, per_case


def run(paths: list[Path]) -> dict[str, Any]:
    """加载真实历史语料, 同库消融 AST 结构边并交叉两种策略测量。"""
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        raise DMSAError(f"plan 文件不存在: {missing}")
    items = load_items(paths)
    matrix: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as raw:
        memory = CodingMemory(Path(raw) / "structure-probe.sqlite")
        try:
            cases = tuple(
                case
                for index, entry in enumerate(items)
                if (case := publish(memory, entry, index)) is not None
            )
            if not cases:
                raise DMSAError("real corpus produced no publishable cases")
            placeholders = ",".join("?" for _ in STRUCTURE_REL_TYPES)
            row = memory.store.db.execute(
                f"SELECT COUNT(*) FROM code_relations WHERE rel_type IN ({placeholders})",
                STRUCTURE_REL_TYPES,
            ).fetchone()
            edges_total = int(row[0])
            present_scores = {
                name: _score(memory, cases, SearchPolicy(**params))
                for name, params in POLICIES.items()
            }
            memory.store.db.execute(
                f"DELETE FROM code_relations WHERE rel_type IN ({placeholders})",
                STRUCTURE_REL_TYPES,
            )
            deleted_scores = {
                name: _score(memory, cases, SearchPolicy(**params))
                for name, params in POLICIES.items()
            }
            for name in POLICIES:
                present, per_present = present_scores[name]
                deleted, per_deleted = deleted_scores[name]
                recall_pairs = [
                    (old[1], new[1])
                    for old, new in zip(per_present, per_deleted, strict=True)
                ]
                matrix[name] = {
                    "ast_edges_present": present,
                    "ast_edges_deleted": deleted,
                    "delta": {
                        "recall": round(deleted["recall"] - present["recall"], 4),
                        "ndcg": round(deleted["ndcg"] - present["ndcg"], 4),
                    },
                    "cases_recall_improved_when_deleted": sum(
                        1 for old, new in recall_pairs if new > old
                    ),
                    "cases_recall_regressed_when_deleted": sum(
                        1 for old, new in recall_pairs if new < old
                    ),
                }
        finally:
            memory.close()
    return {
        "schema_version": 1,
        "evaluation_type": "real_corpus_ablation_proxy_not_official",
        "official_score": None,
        "corpus": {
            "plan_files": [path.name for path in paths],
            "items_loaded": len(items),
            "cases": len(cases),
            "repos": sorted({entry["case"]["repo"] for entry in items}),
        },
        "structure_edges_deleted": edges_total,
        "structure_rel_types": list(STRUCTURE_REL_TYPES),
        "matrix": matrix,
        "verdict": (
            "AST 结构关系(calls/flows/imports)消融探针: 同库先测边在场、删边复测。"
            "official_score 恒为 null, 检索侧代理指标; 默认策略不消费关系扩展时"
            "预期零差异, 差异应集中在 relation_window 开启的臂。"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    """打印结论, 必须显式给出计划文件, 可选写入 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    payload = json.dumps(run(args.plan), ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
