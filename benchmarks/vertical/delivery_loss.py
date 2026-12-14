"""把「检索召回高但端到端低」拆成四层交付损耗报表，并给出逐题归因。

四层口径（自上游到下游）：

1. ``candidate_pool``  候选：检索前写进记忆库的会话数与分块数（来自检索落盘）。
2. ``selected``        入选：top-k 排出来的会话里是否含有 gold 会话（QA 行自带的
   ``evidence_recall``；可用 ``--hits`` 独立复核）。
3. ``delivered``       实际返回：装包后的证据正文里是否出现 gold 答案串。
4. ``visible``         Answer 可见前缀：提示 token 数是否仍在 ``num_ctx`` 之内。

归因桶互斥且按顺序判定：答对 → 未入选 → 入选但答案没进证据 → 答案进了证据仍答错。

**代理口径声明**：第 3 层用「gold 答案串是否出现在交付证据里」做代理，它会漏掉
换一种说法表达同一事实的证据，也会把恰好同名的无关串算成命中；因此本模块的
``answer_in_delivered`` 不是人工事实性审计，``official_score`` 恒为 null。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from benchmarks.vertical.evidence_join import (
    EvidenceJoinError as EvidenceJoinError,
)
from benchmarks.vertical.evidence_join import (
    join_validate,
    read_evidence,
    verify_evidence_digest,
)
from benchmarks.vertical.miss_attribution import attribute

_WS = re.compile(r"\s+")

BUCKETS = (
    "answered_correct",
    "gold_session_not_selected",
    "selected_but_answer_not_delivered",
    "answer_delivered_but_wrong",
)


def normalize(text: str) -> str:
    """小写并折叠空白，供答案串包含判断使用。"""
    return _WS.sub(" ", str(text)).strip().lower()


def answer_in_text(golds: list[Any], text: str) -> bool:
    """任一 gold 答案串（规范化后）是否出现在正文里。"""
    haystack = normalize(text)
    return any(normalize(gold) and normalize(gold) in haystack for gold in golds)


def read_hits(path: Path | None) -> dict[str, dict[str, Any]]:
    """按 question_id 索引检索命中落盘；未提供时返回空表。"""
    if path is None:
        return {}
    index: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                index[str(row["question_id"])] = row
    return index


def classify(selected: bool, delivered: bool, correct: bool) -> str:
    """按自上游到下游的顺序把一道题归进唯一归因桶。"""
    if correct:
        return "answered_correct"
    if not selected:
        return "gold_session_not_selected"
    if not delivered:
        return "selected_but_answer_not_delivered"
    return "answer_delivered_but_wrong"


def rate(count: int, total: int) -> float | None:
    """比率；分母为 0 时返回 None 而不是 0。"""
    return round(count / total, 4) if total else None


def qa_rows(qa: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """兼容两种落盘形状：顶层 ``rows`` 与 ``runs[0].rows``（answer_replay 口径）。"""
    if "rows" in qa:
        return list(qa["rows"]), dict(qa.get("run_metadata", {}))
    run = qa["runs"][0]
    spec = dict(run.get("spec", {}))
    return list(run["rows"]), {**spec, "num_ctx": run.get("num_ctx"), "model": spec.get("model")}


def build(args: argparse.Namespace) -> dict[str, Any]:
    """读取三份落盘并产出四层报表；合表前先做联合校验。"""
    qa = json.loads(args.qa.read_text("utf8"))
    source_rows, meta = qa_rows(qa)
    num_ctx = int(meta.get("num_ctx") or 0)
    top_k = int(args.top_k or meta.get("top_k") or 5)
    retrieval = json.loads(args.retrieval.read_text("utf8")) if args.retrieval else {}
    pool = {str(row["question_id"]): row for row in retrieval.get("rows", [])}
    evidence = read_evidence(args.evidence)
    digest_checked = verify_evidence_digest(args.evidence, meta)
    retrieval_fingerprint = (retrieval.get("run_metadata", {}).get("embedder") or {}).get(
        "fingerprint"
    )
    join_summary = join_validate(
        source_rows,
        evidence,
        pool,
        arm=args.arm,
        retrieval_arm=args.retrieval_arm or args.arm,
        embedding_fingerprint=retrieval_fingerprint,
    )
    hits = read_hits(args.hits)
    rows: list[dict[str, Any]] = []
    for row in source_rows:
        qid = str(row["question_id"])
        arm = row["arms"].get(args.arm)
        if arm is None:
            continue
        line = evidence.get((qid, args.arm), {})
        text = str(line.get("evidence", ""))
        golds = list(row.get("gold_answer") or [])
        source = pool.get(qid, {})
        arm_recall = arm.get("evidence_recall")
        if arm_recall is None and args.retrieval_arm:
            retrieved = (source.get("arms") or {}).get(args.retrieval_arm, {})
            recall = retrieved.get("recall_any")
            if isinstance(recall, dict):
                recall = recall.get(str(top_k))
            selected = bool(recall)
            selected_source = "retrieval_scores"
        else:
            selected = bool(arm_recall)
            selected_source = "qa_row"
        delivered = answer_in_text(golds, text)
        correct = bool(arm.get("substring"))
        hit_row = hits.get(qid)
        cross = None
        if hit_row is not None:
            ranked = set(hit_row.get("ranked") or [])
            gold_sessions = set(hit_row.get("gold_session_ids") or [])
            cross = bool(ranked & gold_sessions)
        prompt_tokens = arm.get("prompt_tokens")
        fits = int(prompt_tokens) <= num_ctx if prompt_tokens not in (None, 0) and num_ctx else None
        visible = fits
        rows.append(
            {
                "question_id": qid,
                "question_type": row.get("question_type"),
                "abstained": bool(arm.get("abstained")),
                "candidate_pool": {
                    "admitted_sessions": source.get("admitted"),
                    "chunks": source.get("n_chunks"),
                    "total_sessions": row.get("n_sessions"),
                },
                "selected": {
                    "gold_in_top_k": selected,
                    "source": selected_source,
                    "hits_crosscheck": cross,
                },
                "delivered": {
                    "evidence_chars": arm.get("evidence_chars"),
                    "answer_in_delivered": delivered,
                },
                "visible": {
                    "prompt_tokens": prompt_tokens,
                    "num_ctx": num_ctx or None,
                    "fits_context": visible,
                },
                "substring": correct,
                "f1": arm.get("f1"),
                "bucket": classify(selected, delivered, correct),
            }
        )
    answered = [r for r in rows if not r["abstained"]]
    buckets = {name: sum(1 for r in answered if r["bucket"] == name) for name in BUCKETS}
    selected_rows = [r for r in answered if r["selected"]["gold_in_top_k"]]
    delivered_rows = [r for r in answered if r["delivered"]["answer_in_delivered"]]
    crosschecked = [r for r in answered if r["selected"]["hits_crosscheck"] is not None]
    fits = [r for r in answered if r["visible"]["fits_context"] is not None]
    return {
        "official_score": None,
        "purpose": "检索召回高但端到端低的四层交付损耗拆解与逐题归因",
        "arm": args.arm,
        "inputs": {
            "qa": str(args.qa),
            "evidence": str(args.evidence),
            "retrieval": str(args.retrieval) if args.retrieval else None,
            "hits": str(args.hits) if args.hits else None,
            "qa_git_commit": meta.get("git_commit"),
            "model": meta.get("model"),
            "top_k": meta.get("top_k"),
            "max_chars": meta.get("max_chars"),
            "judge_verified": meta.get("judge_verified"),
        },
        "join_validation": {
            "evidence_digest_checked": digest_checked,
            "ranking_arm": args.retrieval_arm or args.arm,
            "embedding_fingerprint": retrieval_fingerprint,
            **join_summary,
        },
        "layer_rates": {
            "n_questions": len(rows),
            "n_answered": len(answered),
            "n_abstained": len(rows) - len(answered),
            "selected_rate": rate(len(selected_rows), len(answered)),
            "delivered_answer_rate": rate(len(delivered_rows), len(answered)),
            "end_to_end_rate": rate(buckets["answered_correct"], len(answered)),
            "conditional_accuracy_on_selected": rate(
                sum(1 for r in selected_rows if r["substring"]), len(selected_rows)
            ),
            "conditional_accuracy_on_delivered": rate(
                sum(1 for r in delivered_rows if r["substring"]), len(delivered_rows)
            ),
            "prompt_fits_context_rate": rate(
                sum(1 for r in fits if r["visible"]["fits_context"]), len(fits)
            ),
            "n_prompt_tokens_recorded": len(fits),
        },
        "buckets": buckets,
        "bucket_rates": {name: rate(count, len(answered)) for name, count in buckets.items()},
        "selection_crosscheck": {
            "n_crosschecked": len(crosschecked),
            "n_disagree": sum(
                1
                for r in crosschecked
                if r["selected"]["hits_crosscheck"] != r["selected"]["gold_in_top_k"]
            ),
            "selected_source": sorted({str(r["selected"]["source"]) for r in answered}),
        },
        "by_question_type": _by_type(answered),
        "miss_attribution": attribute(rows),
        "rows": rows,
        "caveats": (
            "answer_in_delivered 是 gold 答案串的字符串代理，既会漏掉换说法表达的证据，"
            "也会把同名的无关串算成命中；它不是人工事实性审计，official_score 恒为 null。"
            "prompt_tokens 缺失的行不参与可见前缀统计，n_prompt_tokens_recorded 如实给出分母。"
        ),
    }


def _by_type(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """按题型汇总四层比率与归因桶，便于定位最弱题型。"""
    types: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        types.setdefault(str(row["question_type"]), []).append(row)
    summary: dict[str, Any] = {}
    for name, group in sorted(types.items()):
        summary[name] = {
            "n": len(group),
            "selected_rate": rate(
                sum(1 for r in group if r["selected"]["gold_in_top_k"]), len(group)
            ),
            "delivered_answer_rate": rate(
                sum(1 for r in group if r["delivered"]["answer_in_delivered"]), len(group)
            ),
            "end_to_end_rate": rate(sum(1 for r in group if r["substring"]), len(group)),
            "buckets": {b: sum(1 for r in group if r["bucket"] == b) for b in BUCKETS},
        }
    return summary


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--retrieval", type=Path)
    parser.add_argument("--hits", type=Path)
    parser.add_argument("--arm", required=True)
    parser.add_argument("--retrieval-arm", help="QA 行缺 evidence_recall 时改用检索落盘的这个臂")
    parser.add_argument(
        "--top-k", type=int, help="读取 recall_any 时用的 k；默认取 QA 元数据，再默认 5"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    brief = {k: report[k] for k in ("layer_rates", "buckets", "selection_crosscheck")}
    print(json.dumps(brief, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
