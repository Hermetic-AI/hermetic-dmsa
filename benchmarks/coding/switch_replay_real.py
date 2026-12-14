"""七个 SearchPolicy 开关在真实提交历史语料上的配对检索回放。

用独立确认集冻结计划（ext 批次与旧计划）里的真实历史作检索语料：每个任务
两种噪声条件（仅相关历史 / 相关+干扰历史），查询为真实提交标题，金标 =
相关历史轮次实际产出的全部切片。逐开关单变量配对回放（默认 vs 开启），
测量召回 / NDCG / 交付 token 预算合规（±5%）与门禁 v3 裁决，为
「改默认值待真实语料配对净增证据」补检索侧证据。official_score 恒为 null；
测得的是检索侧代理指标，不等于解题器任务净增。

用法::

    python -m benchmarks.coding.switch_replay_real --plan independent-plan.json ...
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.contrast_preflight import preflight
from benchmarks.coding.switch_eligibility import eligibility_for
from benchmarks.coding.switch_replay import TOKEN_TOLERANCE, VALUES
from dmsa.errors import DMSAError
from dmsa.gradient import RetrievalPolicy, gate, run_replay
from dmsa.gradient.replay_models import ReplayCase
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

TOP_K = 5


def load_items(paths: list[Path]) -> list[dict[str, Any]]:
    """按 (repo, revision, noise) 去重合并计划文件, 金标取相关条件轮次的 request_id。"""
    per_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    gold_requests: dict[tuple[str, str], set[str]] = {}
    for path in paths:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        for item in manifest["items"]:
            case = item["case"]
            key = (case["repo"], case["revision"], item["noise"])
            entry = per_key.setdefault(
                key, {"case": case, "noise": item["noise"], "turns": item["history"]}
            )
            if item["noise"] == "relevant":
                gold_requests.setdefault(
                    (case["repo"], case["revision"]),
                    {str(turn["request_id"]) for turn in item["history"]},
                )
    items: list[dict[str, Any]] = []
    for key in sorted(per_key):
        entry = per_key[key]
        case = entry["case"]
        fallback = {str(turn["request_id"]) for turn in entry["turns"]}
        entry["gold_requests"] = gold_requests.get((case["repo"], case["revision"]), fallback)
        items.append(entry)
    return items


def publish(memory: CodingMemory, entry: dict[str, Any], index: int) -> ReplayCase | None:
    """把一个任务的历史轮次写入独立 scope, 返回带金标切片的回放样本。"""
    scope = f"rr{index:04d}"
    gold: list[str] = []
    for turn in entry["turns"]:
        before = {str(row["id"]) for row in memory.store.rows(scope)}
        memory.add(
            str(turn["request_id"]),
            scope,
            str(turn["session_id"]),
            [SourceMessage(str(msg["role"]), str(msg["content"])) for msg in turn["messages"]],
        )
        after = {str(row["id"]) for row in memory.store.rows(scope)}
        if str(turn["request_id"]) in entry["gold_requests"]:
            gold.extend(sorted(after - before))
    unique_gold = tuple(sorted(set(gold)))
    if not unique_gold:
        return None
    case = entry["case"]
    return ReplayCase(
        case_id=f"{case['repo']}-{case['revision'][:7]}-{entry['noise']}",
        user_id=scope,
        query=str(case["query"]),
        relevant_ids=unique_gold,
        slice=f"{case['split']}/{case['kind']}",
        noise_group=entry["noise"],
        top_k=TOP_K,
    )


def _group_means(
    cases: tuple[ReplayCase, ...], results: Any
) -> dict[str, dict[str, float]]:
    """按噪声条件分组汇总两臂召回。"""
    buckets: dict[str, dict[str, list[float]]] = {}
    for case, before, after in zip(cases, results.before, results.after, strict=True):
        bucket = buckets.setdefault(case.noise_group, {"default": [], "enabled": []})
        bucket["default"].append(before.recall)
        bucket["enabled"].append(after.recall)
    out: dict[str, dict[str, float]] = {}
    for group, values in sorted(buckets.items()):
        out[group] = {
            "default": round(sum(values["default"]) / len(values["default"]), 4),
            "enabled": round(sum(values["enabled"]) / len(values["enabled"]), 4),
        }
    return out


def measure(name: str, memory: CodingMemory, cases: tuple[ReplayCase, ...]) -> dict[str, Any]:
    """对单个开关在真实历史语料上跑配对回放, 返回机器可读结论。

    先跑对照预检（方案 §2.2）: ``eligible`` 用该开关的可触发先验逐案判定,
    ``n_eligible`` 是真实可触发数; 全组输入无变化时 ``contrast`` 报
    ``no_effective_contrast`` 与停机标记, 此时检索侧指标没有对照意义。
    """
    value = VALUES[name]
    baseline = SearchPolicy()
    candidate = SearchPolicy(**{name: value})
    predicate = eligibility_for(name)
    contrast = preflight(
        memory, cases, baseline, candidate, top_k=TOP_K,
        eligible=lambda case: predicate(memory, case),
    )
    report = run_replay(
        memory,
        RetrievalPolicy(baseline),
        RetrievalPolicy(candidate),
        cases,
        top_k=TOP_K,
        max_chars=baseline.max_chars,
        max_tokens=baseline.max_tokens,
        development_only=True,
    )
    delta = (report.tokens_after - report.tokens_before) / max(1, report.tokens_before)
    recall_up = report.mean_recall_after > report.mean_recall_before
    ndcg_up = report.mean_ndcg_after > report.mean_ndcg_before
    budget_ok = abs(delta) <= TOKEN_TOLERANCE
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
        "recall_by_noise_group": _group_means(cases, report),
        "tokens": {
            "default": report.tokens_before,
            "enabled": report.tokens_after,
            "delta_ratio": round(delta, 4),
        },
        "budget_compliant": budget_ok,
        "hit_sets_changed": any(
            before.retrieved_ids != after.retrieved_ids
            for before, after in zip(report.before, report.after, strict=True)
        ),
        "contrast": {
            key: contrast[key]
            for key in (
                "n_cases",
                "eligibility",
                "n_eligible",
                "n_triggered",
                "candidate_changes",
                "order_changes",
                "body_changes",
                "lead_window_changes",
                "token_ratio_min",
                "token_ratio_max",
                "verdict",
                "stop_expensive_generation",
            )
        },
        "gate_version": report.gate_version,
        "gate_passed": bool(gate(report)),
        "report_hash": report.report_hash,
        "support": "real_commit_history_corpus",
        "default_decision": (
            "candidate_pending_solver_confirmation"
            if budget_ok and (recall_up or ndcg_up)
            else "keep_manual"
        ),
    }
    return row


def run(paths: list[Path]) -> dict[str, Any]:
    """加载真实历史语料并逐开关测量, 不改默认值、不改写既有结果。"""
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        raise DMSAError(f"plan 文件不存在: {missing}")
    items = load_items(paths)
    with tempfile.TemporaryDirectory() as raw:
        memory = CodingMemory(Path(raw) / "switch-replay-real.sqlite")
        try:
            cases: list[ReplayCase] = []
            skipped = 0
            for index, entry in enumerate(items):
                case = publish(memory, entry, index)
                if case is None:
                    skipped += 1
                else:
                    cases.append(case)
            if not cases:
                raise DMSAError("real corpus produced no publishable cases")
            tuple_cases = tuple(cases)
            switches = {name: measure(name, memory, tuple_cases) for name in VALUES}
        finally:
            memory.close()
    improved = [
        name
        for name, row in switches.items()
        if row["mean_recall"]["enabled"] > row["mean_recall"]["default"]
        or row["mean_ndcg"]["enabled"] > row["mean_ndcg"]["default"]
    ]
    return {
        "schema_version": 1,
        "evaluation_type": "real_corpus_proxy_not_official",
        "official_score": None,
        "gate_version": "offline-rsi-gate-v3",
        "token_tolerance": TOKEN_TOLERANCE,
        "corpus": {
            "plan_files": [path.name for path in paths],
            "items_loaded": len(items),
            "cases": len(cases),
            "skipped_zero_gold": skipped,
            "repos": sorted({entry["case"]["repo"] for entry in items}),
        },
        "switches": switches,
        "real_net_gain_switches": improved,
        "verdict": (
            "七个开关逐个在真实提交历史语料上配对检索回放; 语料来自冻结独立确认集"
            "计划的真实历史轮次, 查询为真实提交标题, 金标为相关轮次全部切片。"
            "official_score 恒为 null, 检索侧净增为代理证据, 不等于解题器任务净增;"
            "解题器侧确认前不改全局默认值。"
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
