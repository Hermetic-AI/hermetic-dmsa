"""字段级归因审计：在一组已知错配风险的最小反例上测"验证测试 ↔ 补丁"的绑定正确率。

边界声明：本审计只主张**字段级的补丁↔测试绑定**，与 BPMA / AuditEval
（Vidrih 2026, Zenodo 21654958）的**记录级**五类 provenance 查询（origin /
supersession / attribution / belief-at-time / contamination）是不同层级，不可混同。
本脚本不调用任何模型，也不改动任何已有结果文件。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.coding.attribution_cases import CASES, Case
from benchmarks.coding.attribution_extra_cases import EXTRA_CASES

NODEID = re.compile(r"[\w./-]+\.py::[\w.\[\]-]+(?:::[\w.\[\]-]+)*")
SCOPE = "audit"
SESSION = "audit-session"
COMPETITORS = ("mem0", "zep", "letta")


def probe_competitors() -> list[dict[str, Any]]:
    """只在依赖确实可导入时才算可运行；否则如实记为跳过。"""
    rows = []
    for name in COMPETITORS:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        rows.append(
            {
                "system": name,
                "status": "available" if found else "skipped",
                "reason": "" if found else "依赖缺失：本项目虚拟环境未安装该包",
            }
        )
    return rows


def read_cards(db: Any) -> list[dict[str, Any]]:
    """读出每张卡的版本信息与字段级证据区间。"""
    cards = []
    for row in db.execute(
        "SELECT c.id,c.text,c.paths,c.outcome,v.patch_key,v.path,v.topic,v.closed "
        "FROM chunks c LEFT JOIN episode_versions v ON v.user_id=c.user_id AND v.card=c.id "
        "WHERE c.user_id=? AND c.role='episode' ORDER BY c.id",
        (SCOPE,),
    ).fetchall():
        fields = []
        for field, chunk, start, end, text, cstart in db.execute(
            "SELECT e.field,e.chunk,e.start,e.end,c.text,c.start FROM evidence_fields e "
            "JOIN chunks c ON c.user_id=e.user_id AND c.id=e.chunk WHERE e.user_id=? AND e.card=? "
            "ORDER BY e.field,e.chunk,e.start",
            (SCOPE, row["id"]),
        ).fetchall():
            fields.append(
                {
                    "field": field,
                    "chunk": chunk,
                    "start": start,
                    "end": end,
                    "text": text[start - cstart : end - cstart],
                }
            )
        cards.append(
            {
                "card": row["id"],
                "outcome": row["outcome"],
                "paths": row["paths"],
                "patch_key": row["patch_key"],
                "version_path": row["path"],
                "topic": row["topic"],
                "closed": row["closed"],
                "card_text": row["text"],
                "evidence_fields": fields,
            }
        )
    return cards


def judge(case: Case, card: dict[str, Any]) -> dict[str, Any]:
    """按人工 ground truth 判定一张卡绑定是否正确。"""
    patch_text = "\n".join(f["text"] for f in card["evidence_fields"] if f["field"] == "patch")
    validation = "\n".join(f["text"] for f in card["evidence_fields"] if f["field"] == "validation")
    marker = next((m for m in case.patch_markers if m in patch_text), "UNKNOWN_PATCH")
    tests = sorted(set(NODEID.findall(validation)))
    truth = set(case.truth)
    truth_tests = {test for _marker, test in case.truth}
    if not tests:
        kind = "unrelated_anonymous_pass" if not truth else "no_test_bound"
        return {"bound_patch": marker, "bound_tests": [], "verdict": "wrong", "type": kind}
    wrong = [t for t in tests if (marker, t) not in truth]
    if not wrong:
        return {
            "bound_patch": marker,
            "bound_tests": tests,
            "verdict": "correct",
            "type": "correct",
        }
    if not truth:
        kind = "no_ground_truth"
    elif any(t in truth_tests for t in wrong):
        kind = "wrong_patch"
    else:
        kind = "unrelated_test"
    return {"bound_patch": marker, "bound_tests": tests, "verdict": "wrong", "type": kind}


def run_case(case: Case) -> dict[str, Any]:
    """在临时库上真实写入并审计一个反例。"""
    from dmsa.memory import CodingMemory, SourceMessage

    with tempfile.TemporaryDirectory() as tmp:
        memory = CodingMemory(str(Path(tmp) / "audit.db"))
        try:
            for index, turn in enumerate(case.turns):
                memory.add(
                    f"{case.id}-{index}",
                    SCOPE,
                    SESSION,
                    [SourceMessage(m.role, m.content) for m in turn],
                )
            cards = read_cards(memory.store.db)
        finally:
            memory.close()
    judged = [{**card, **judge(case, card)} for card in cards]
    correct = sum(1 for c in judged if c["verdict"] == "correct")
    bound = {(c["bound_patch"], t) for c in judged for t in c["bound_tests"]}
    missing = sorted(f"{m}::{t}" for m, t in case.truth if (m, t) not in bound)
    return {
        "id": case.id,
        "title": case.title,
        "category": case.category,
        "note": case.note,
        "input_messages": [
            {"turn": i, "role": m.role, "content": m.content}
            for i, turn in enumerate(case.turns)
            for m in turn
        ],
        "ground_truth": [{"patch_marker": m, "test": t} for m, t in case.truth],
        "generated_cards": judged,
        "n_cards": len(judged),
        "n_correct": correct,
        "binding_rate": (correct / len(judged)) if judged else None,
        "missing_bindings": missing,
        "wrong_types": dict(Counter(c["type"] for c in judged if c["verdict"] == "wrong")),
    }


def main() -> None:
    """跑完整反例集并落盘。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extra", action="store_true", help="并入 EXTRA_CASES 追加反例")
    parser.add_argument("--strict", action="store_true", help="退回只认文件名对应的严格口径")
    args = parser.parse_args()
    if args.strict:
        from dmsa.memory.adapters import code, verification

        verification.match_rank = lambda test, path: 2 if code.matches_test(test, path) else 0
    cases = [run_case(case) for case in (*CASES, *(EXTRA_CASES if args.extra else ()))]
    total_cards = sum(c["n_cards"] for c in cases)
    total_correct = sum(c["n_correct"] for c in cases)
    truth_pairs = sum(len(c["ground_truth"]) for c in cases)
    covered = truth_pairs - sum(len(c["missing_bindings"]) for c in cases)
    wrong_types: Counter[str] = Counter()
    for case in cases:
        wrong_types.update(case["wrong_types"])
    output = {
        "boundary": (
            "只主张字段级的补丁↔测试绑定；与 BPMA / AuditEval (Vidrih 2026, Zenodo 21654958) "
            "的记录级五类 provenance 查询不同层级，不可混同。"
        ),
        "scope": "仅 hermetic-dmsa 自身；未运行任何模型，未改动既有结果文件",
        "mode": "strict" if args.strict else "relaxed",
        "extra_cases": bool(args.extra),
        "n_cases": len(cases),
        "n_ground_truth_pairs": truth_pairs,
        "n_generated_cards": total_cards,
        "n_correct_cards": total_correct,
        "binding_rate": (total_correct / total_cards) if total_cards else None,
        "ground_truth_coverage": (covered / truth_pairs) if truth_pairs else None,
        "wrong_type_distribution": dict(wrong_types),
        "competitors": probe_competitors(),
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps({k: output[k] for k in ("n_cases", "n_generated_cards", "n_correct_cards")}))
    print("binding_rate", output["binding_rate"], "coverage", output["ground_truth_coverage"])
    print("wrong_types", output["wrong_type_distribution"])


if __name__ == "__main__":
    main()
