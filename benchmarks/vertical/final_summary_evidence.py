"""把检索命中标签接回冻结证据回答，分离“没给够”与“用不好”.

重放结果本身通常不含 ``evidence_recall``；本模块只按 question_id 连接已有
检索/QA 产物，不重新检索、不调用模型。缺失标签进入 ``unknown``，不能默认
算成命中或未命中。
"""

from __future__ import annotations

from typing import Any


def sparse_recall_from_qa(
    qa_report: dict[str, Any], arm: str = "sparse_evidence"
) -> dict[str, bool]:
    """从 QA 行提取实际提供给模型的 top-5 证据是否覆盖 gold 会话."""
    recall: dict[str, bool] = {}
    for row in qa_report.get("rows", []):
        values = row.get("arms", {}).get(arm)
        if isinstance(values, dict) and values.get("evidence_recall") is not None:
            recall[str(row["question_id"])] = bool(values["evidence_recall"])
    return recall


def recall_from_retrieval(
    retrieval_report: dict[str, Any], arm: str = "hybrid", k: str = "5"
) -> dict[str, bool]:
    """从检索报告提取 R@k；只用于同一库、同一 scope 的逐题对齐."""
    recall: dict[str, bool] = {}
    for row in retrieval_report.get("rows", []):
        values = row.get("arms", {}).get(arm, {})
        hit = values.get("recall_any", {}).get(k)
        if hit is not None:
            recall[str(row["question_id"])] = bool(hit)
    return recall


def _ratio(numerator: int, denominator: int) -> float | None:
    """安全比例；空组返回 None."""
    return round(numerator / denominator, 4) if denominator else None


def collect_evidence_splits(
    model_compare: dict[str, Any],
    forced_compare: dict[str, Any],
    extra_compares: list[dict[str, Any]],
    recall_by_question: dict[str, bool],
) -> list[dict[str, Any]]:
    """汇总默认、强制与追加模型报告的证据分层."""
    result = model_evidence_splits(model_compare, recall_by_question)
    result.extend(model_evidence_splits(forced_compare, recall_by_question))
    for report in extra_compares:
        result.extend(model_evidence_splits(report, recall_by_question))
    return result


def model_evidence_splits(
    report: dict[str, Any], recall_by_question: dict[str, bool]
) -> list[dict[str, Any]]:
    """逐模型生成证据分层；标签重复时保留各 run 的独立条目."""
    result: list[dict[str, Any]] = []
    for run in report.get("runs", []):
        overall = run.get("metrics", {}).get("overall", {})
        arm = next(iter(overall), "")
        if not arm:
            continue
        prompt_mode = run.get("prompt_mode") or (
            "answer_anyway" if run.get("force_answer") else "memory"
        )
        result.append(
            {
                "label": run.get("spec", {}).get("label"),
                "arm": arm,
                "prompt_mode": prompt_mode,
                "evidence_split": evidence_split(run.get("rows", []), arm, recall_by_question),
                "autonomous_abstention": autonomous_abstention(
                    run.get("rows", []), arm, recall_by_question
                ),
            }
        )
    return result


def evidence_split_markdown(summary: dict[str, Any]) -> list[str]:
    """渲染模型 × 证据命中层表格；无分层结果时不输出段落."""
    evidence_rows = summary.get("model_evidence_splits_120", [])
    if not evidence_rows:
        return []
    lines = [
        "",
        "### Answer quality by actual sparse top-5 evidence recall",
        "",
        "| Label | Mode | Hit n | Hit answer acc | Miss n | Miss answer acc | "
        "Miss e2e | Unknown n |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for item in evidence_rows:
        split = item.get("evidence_split", {})
        hit = split.get("hit", {})
        miss = split.get("miss", {})
        unknown = split.get("unknown", {})
        lines.append(
            f"| {item.get('label')} | {item.get('prompt_mode') or 'memory'} | "
            f"{hit.get('cases')} | {hit.get('answer_accuracy')} | "
            f"{miss.get('cases')} | {miss.get('answer_accuracy')} | "
            f"{miss.get('end_to_end_accuracy')} | {unknown.get('cases')} |"
        )
    lines.extend(["", "### Autonomous abstention (same gold-miss proxy)", ""])
    lines.append("| Label | abstain | correct on miss | false on hit | P | R |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for item in evidence_rows:
        gate = item.get("autonomous_abstention") or {}
        if gate.get("status", "").startswith("unavailable"):
            continue
        lines.append(
            f"| {item.get('label')} | {gate.get('abstain_rate')} | "
            f"{gate.get('correct_abstain_on_miss')} | "
            f"{gate.get('false_abstain_on_hit')} | "
            f"{gate.get('abstain_precision')} | {gate.get('abstain_recall')} |"
        )
    return lines


def autonomous_abstention(
    rows: list[dict[str, Any]], arm: str, recall_by_question: dict[str, bool]
) -> dict[str, Any]:
    """统计模型自主弃答的 P/R；没有可靠 gold 召回标签时返回 unavailable."""
    labeled: list[tuple[dict[str, Any], bool]] = []
    for row in rows:
        question_id = str(row.get("question_id"))
        values = row.get("arms", {}).get(arm)
        if isinstance(values, dict) and question_id in recall_by_question:
            labeled.append((values, recall_by_question[question_id]))
    misses = [item for item, recall in labeled if not recall]
    abstained = [item for item, _ in labeled if item.get("abstained")]
    correct = [item for item, recall in labeled if item.get("abstained") and not recall]
    false = [item for item, recall in labeled if item.get("abstained") and recall]
    if not labeled or not misses:
        return {
            "labeled_cases": len(labeled),
            "status": "unavailable_without_recall_or_misses",
        }
    return {
        "labeled_cases": len(labeled),
        "miss_cases": len(misses),
        "abstain_cases": len(abstained),
        "abstain_rate": _ratio(len(abstained), len(labeled)),
        "correct_abstain_on_miss": len(correct),
        "false_abstain_on_hit": len(false),
        "abstain_precision": _ratio(len(correct), len(abstained)),
        "abstain_recall": _ratio(len(correct), len(misses)),
        "note": "模型自主 UNKNOWN，不是规则门；P/R 以 top-5 gold 会话未命中为代理标签。",
    }


def unknown_answer_abstention(
    rows: list[dict[str, Any]], arm: str, recall_by_question: dict[str, bool]
) -> dict[str, Any]:
    """按首行 UNKNOWN 统计真实自主拒答，不受 force_answer 计分标志影响."""
    labeled: list[tuple[dict[str, Any], bool]] = []
    for row in rows:
        question_id = str(row.get("question_id"))
        values = row.get("arms", {}).get(arm)
        if isinstance(values, dict) and question_id in recall_by_question:
            labeled.append((values, recall_by_question[question_id]))
    misses = [item for item, recall in labeled if not recall]
    unknown = [
        item for item, _ in labeled
        if str(item.get("answer") or "").strip().upper().startswith("UNKNOWN")
    ]
    correct = [item for item, recall in labeled if not recall and item in unknown]
    false = [item for item, recall in labeled if recall and item in unknown]
    answered_miss = [
        item for item, recall in labeled
        if not recall
        and not str(item.get("answer") or "").strip().upper().startswith("UNKNOWN")
        and str(item.get("answer_raw") or "").strip()
    ]
    empty_miss = [
        item for item, recall in labeled
        if not recall
        and not str(item.get("answer") or "").strip().upper().startswith("UNKNOWN")
        and not str(item.get("answer_raw") or "").strip()
    ]
    return {
        "labeled_cases": len(labeled),
        "miss_cases": len(misses),
        "unknown_answer_cases": len(unknown),
        "correct_unknown_on_miss": len(correct),
        "false_unknown_on_hit": len(false),
        "answered_on_miss": len(answered_miss),
        "empty_on_miss": len(empty_miss),
        "unknown_precision": _ratio(len(correct), len(unknown)),
        "unknown_recall_on_miss": _ratio(len(correct), len(misses)),
        "answer_rate_on_miss": _ratio(len(answered_miss), len(misses)),
        "note": "直接识别首行 UNKNOWN；force_answer 只改变计分，不阻止模型拒答。",
    }


def evidence_split(
    rows: list[dict[str, Any]], arm: str, recall_by_question: dict[str, bool]
) -> dict[str, Any]:
    """按证据命中/未命中/未知分组统计作答与答对.

    ``answer_accuracy`` 只在组内已作答样本上计算；``e2e_accuracy`` 把弃答
    记为未答对。两者并列，避免把高弃答选择效应误读成模型能力。
    """
    groups: dict[str, list[dict[str, Any]]] = {"hit": [], "miss": [], "unknown": []}
    for row in rows:
        values = row.get("arms", {}).get(arm)
        if not isinstance(values, dict):
            continue
        question_id = str(row.get("question_id"))
        if question_id not in recall_by_question:
            key = "unknown"
        else:
            key = "hit" if recall_by_question[question_id] else "miss"
        groups[key].append(values)
    result: dict[str, Any] = {}
    for key, items in groups.items():
        answered = [item for item in items if not item.get("abstained")]
        correct = [item for item in items if item.get("substring")]
        correct_answered = [item for item in answered if item.get("substring")]
        result[key] = {
            "cases": len(items),
            "answered": len(answered),
            "correct": len(correct),
            "answer_accuracy": _ratio(len(correct_answered), len(answered)),
            "end_to_end_accuracy": _ratio(len(correct), len(items)),
            "mean_f1": (
                round(sum(float(item.get("f1") or 0.0) for item in items) / len(items), 4)
                if items
                else None
            ),
        }
    return result
