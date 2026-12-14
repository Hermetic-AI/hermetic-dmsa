"""偏好题 LLM judge 离线重判（基于既有结果，不重新生成回答）.

为什么需要：``qa_cli --judge`` 会重新检索并重新生成全部答案，成本高且会引入
新的模型噪声。本模块直接读取既有结果里的 ``answer_raw``，只对偏好题调用
judge，并输出可交给人工标注的审计 JSONL。

纪律：
- ``verified`` 恒为 ``False``；没有双人标注与 ≥90% 一致率记录前，judge 结果
  只作参考，不进主指标、不用于反向调检索参数；
- 输出始终声明 ``official_score: null``；
- 单条 judge 调用失败记为 ``ERROR``，不中断整批。

用法::

    .venv/Scripts/python.exe -m benchmarks.vertical.preference_judge \
        --results benchmarks/results/vertical-longmemeval-qa-v2.json \
        --arms sparse_evidence sparse_evidence_dated \
        --model qwen3:8b \
        --output benchmarks/results/vertical-preference-judge-v2.json \
        --audit-jsonl benchmarks/results/vertical-preference-judge-audit.jsonl
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.vertical.preference_signals import compare_with_signals
from benchmarks.vertical.qa import DEFAULT_OLLAMA_URL, ask_ollama
from benchmarks.vertical.scoring import (
    JUDGE_PROMPT_VERSION,
    RULE_ROUTING_VERSION,
    judge_score,
    parse_judge_verdict,
    preference_needs_judge,
    rule_confident_verdict,
    rule_score,
)
from dmsa.observability import get_logger, setup_logging

__all__ = ["compare_with_signals"]

_logger = get_logger("benchmarks.vertical.preference_judge")
PREFERENCE_TYPE = "single-session-preference"
VERDICTS = ("ALIGNED", "VIOLATED", "UNRELATED", "ABSTAINED", "UNPARSED", "ERROR")


def cases_from_report(
    report: dict[str, Any], arms: tuple[str, ...] | None = None
) -> list[dict[str, Any]]:
    """从结果 JSON 抽取偏好题样本，每个 question×arm 一条."""
    selected = set(arms or report.get("run_metadata", {}).get("arms", []))
    cases: list[dict[str, Any]] = []
    for row in report.get("rows", []):
        if row.get("question_type") != PREFERENCE_TYPE:
            continue
        golds = row.get("gold_answer") or []
        gold = str(golds[0]) if isinstance(golds, list) and golds else str(golds)
        for arm, values in row.get("arms", {}).items():
            if arm not in selected:
                continue
            answer = values.get("answer") if values.get("abstained") else None
            answer = answer if answer is not None else values.get("answer_raw")
            if answer is None:
                answer = values.get("answer", "")
            cases.append(
                {
                    "case_id": f"{row['question_id']}::{arm}",
                    "question_id": row["question_id"],
                    "arm": arm,
                    "question": row.get("question", ""),
                    "gold": gold,
                    "answer": str(answer),
                    "abstained": bool(values.get("abstained")),
                    "rule": rule_score(answer, gold),
                    "embedding_similarity": (values.get("preference") or {}).get(
                        "embedding_similarity"
                    ),
                }
            )
    return cases


def run_judge(cases: list[dict[str, Any]], chat: Any) -> list[dict[str, Any]]:
    """逐条调用 judge；返回带 verdict/raw/verified 的新列表."""
    judged: list[dict[str, Any]] = []
    for case in cases:
        started = time.time()
        item = dict(case)
        if case.get("abstained"):
            item.update({"verdict": "ABSTAINED", "raw": "", "verified": False})
            item["judge_seconds"] = 0.0
            judged.append(item)
            continue
        if not preference_needs_judge(case.get("rule") or {}):
            verdict = rule_confident_verdict(case["rule"]) or "UNRELATED"
            item.update(
                {
                    "verdict": verdict,
                    "raw": "",
                    "verified": False,
                    "judge_skipped": True,
                    "verdict_source": "rule",
                    "skip_reason": "rule_confident",
                }
            )
            item["judge_seconds"] = 0.0
            judged.append(item)
            continue
        try:

            def call(system: str, user: str) -> str:
                return str(chat(system, user))

            result = judge_score(call, case["question"], case["gold"], case["answer"])
            result["verdict_source"] = "judge"
            item.update(result)
        except Exception as exc:  # 单条失败不终止整批
            item.update({"verdict": "ERROR", "raw": str(exc)[:200], "verified": False})
        item["judge_seconds"] = round(time.time() - started, 2)
        judged.append(item)
    return judged


def summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """统计判定分布与错误数；空列表返回零值."""
    counts = Counter(str(case.get("verdict")) for case in cases)
    return {
        "case_count": len(cases),
        "verdicts": {verdict: counts.get(verdict, 0) for verdict in VERDICTS},
        "human_agreement": None,
        "meets_human_agreement_gate": False,
        "adopted_into_primary_metrics": False,
        "note": "未取得双人标注与 ≥90% 一致率记录，judge 结果不采信、不进主指标。",
    }


def reparse_cases(cases: list[dict[str, Any]]) -> int:
    """用当前解析器重判已保存的 raw，不调用模型；返回变化条数."""
    updated = 0
    for case in cases:
        if "raw" not in case:
            continue
        verdict = parse_judge_verdict(case["raw"])
        if verdict != case.get("verdict"):
            case["previous_verdict"] = case.get("verdict")
            case["verdict"] = verdict
            updated += 1
    return updated


def write_audit_jsonl(
    cases: list[dict[str, Any]], path: str | Path, *, reveal_model_verdict: bool = False
) -> None:
    """导出人工标注文件；默认隐藏 model_verdict，避免锚定标注者."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for case in cases:
            payload = {
                "case_id": case["case_id"],
                "question": case["question"],
                "gold": case["gold"],
                "answer": case["answer"],
                "label": "",
            }
            if reveal_model_verdict:
                payload["model_verdict"] = case.get("verdict")
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def main() -> int:
    """读取既有结果、离线跑 judge 并落盘."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", default=None)
    parser.add_argument("--arms", nargs="+", default=None)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--output", default="benchmarks/results/vertical-preference-judge.json")
    parser.add_argument("--audit-jsonl", default=None)
    parser.add_argument(
        "--reparse",
        default=None,
        help="只对既有 judge JSON 的 raw 离线重解析，不调用模型",
    )
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    if args.reparse:
        source = Path(args.reparse)
        payload = json.loads(source.read_text(encoding="utf-8"))
        cases = payload.get("cases") or []
        updated = reparse_cases(cases)
        payload["summary"] = summarize(cases)
        payload["summary"]["signal_comparison"] = compare_with_signals(cases)
        payload["run_metadata"]["judge_reparsed"] = True
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _logger.info("judge reparsed", updated=updated, output=str(output))
        return 0

    if not args.results:
        parser.error("--results is required unless --reparse is used")
    report = json.loads(Path(args.results).read_text(encoding="utf-8"))
    cases = cases_from_report(report, tuple(args.arms) if args.arms else None)
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        parser.error("no preference cases selected")

    def chat(system: str, user: str) -> str:
        return str(ask_ollama(args.ollama_url, args.model, user, system=system)["answer"])

    judged = run_judge(cases, chat)
    summary = summarize(judged)
    summary["signal_comparison"] = compare_with_signals(judged)
    payload = {
        "run_metadata": {
            "results": str(args.results),
            "model": args.model,
            "judge_prompt_version": JUDGE_PROMPT_VERSION,
            "rule_routing_version": RULE_ROUTING_VERSION,
            "case_count": len(judged),
            "arms": args.arms or report.get("run_metadata", {}).get("arms", []),
            "judge_verified": False,
        },
        "official_score": None,
        "summary": summary,
        "cases": judged,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.audit_jsonl:
        write_audit_jsonl(judged, args.audit_jsonl)
    _logger.info(
        "preference judge wrote results",
        cases=len(judged),
        verdicts=summary["verdicts"],
        output=str(output),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
