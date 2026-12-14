"""离线选择策略，在独立仓库的配对测试上验收后生成冻结发布件。"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Any

from dmsa.gradient.policy import OfflineRSIError, RetrievalPolicy
from dmsa.gradient.replay_models import digest

# 两个 Feature 条件独立验收，各自允许的成功率退步上限为两个百分点。
FEATURE_REGRESSION_LIMIT = 0.02
NOISY_BUG_REGRESSION_LIMIT = 0.02
# bug/relevant 与其他三个子组对称的退步保护（方案 §5.4: 四个子组各自的净增下界
# 均不得低于负 2 个百分点）; 没有它时整体净增会遮住该子组的定向退步。
BUG_RELEVANT_REGRESSION_LIMIT = 0.02


def _delta(row: dict[str, Any]) -> int:
    """两个独立测试进程的退出码决定成败翻转。"""
    return int(row["candidate_exit"] == 0) - int(row["baseline_exit"] == 0)


def _lower(rows: list[dict[str, Any]]) -> float | None:
    """按仓库再按基础任务配对抽样，同题种子和噪声档始终成组。"""
    groups: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[r["repo"]][r["task"]].append(_delta(r))
    if len(groups) < 2 or sum(len(g) for g in groups.values()) < 4:
        return None
    repos = [[statistics.fmean(group) for group in g.values()] for g in groups.values()]
    rng = random.Random(42)
    samples = sorted(
        statistics.mean(
            statistics.mean(rng.choices(tasks, k=len(tasks)))
            for tasks in rng.choices(repos, k=len(repos))
        )
        for _ in range(2000)
    )
    return samples[49]


def _pairing_mismatches(rows: list[dict[str, Any]]) -> list[str]:
    """返回同一基础任务的版本/测试/类型/模型不一致的配对组名.

    同一 (split, repo, task, seed) 的各噪声臂必须共享同一代码版本、测试哈希、
    任务类型与模型, 否则两臂的翻转不是同一对照的结果; ``history_hash`` 允许
    随噪声变化（对应方案 §2.6 配对完整性反例）。
    """
    groups: dict[tuple[str, str, str, int], set[tuple[str, str, str, str]]] = defaultdict(set)
    for r in rows:
        groups[(r["split"], r["repo"], r["task"], r["seed"])].add(
            (r["revision"], r["test_hash"], r["kind"], r["model"])
        )
    return sorted(
        f"{split}/{repo}/{task}/seed{seed}"
        for (split, repo, task, seed), variants in groups.items()
        if len(variants) > 1
    )


def _normalize_frozen(frozen: list[Any]) -> list[tuple[str, str]]:
    """把冻结清单条目统一成 (repo, task) 对; 接受 "repo/task"、二元组或字典."""
    pairs: list[tuple[str, str]] = []
    for item in frozen:
        if isinstance(item, str):
            repo, _, task = item.partition("/")
            pairs.append((repo, task))
        elif isinstance(item, dict):
            pairs.append((str(item["repo"]), str(item["task"])))
        else:
            pairs.append((str(item[0]), str(item[1])))
    return pairs


def _frozen_task_gaps(rows: list[dict[str, Any]], frozen: list[Any]) -> list[str]:
    """返回冻结清单里整题缺席留出组的任务（方案 §2.6: 对照冻结清单查整题缺失）.

    单臂缺失由噪声配对检查负责; 这里只拦「清单上有、回执里完全没有」的整题.
    """
    seen = {(r["split"], r["repo"], r["task"]) for r in rows}
    return sorted(
        f"{repo}/{task}"
        for repo, task in _normalize_frozen(frozen)
        if ("holdout", repo, task) not in seen
    )


def evaluate(trials: dict[str, Any]) -> dict[str, Any]:
    """只在开发仓选策略，留出仓一次验收，缺字段或配对不全时拒绝发布。"""
    policies = {k: RetrievalPolicy.from_dict(v) for k, v in trials["policies"].items()}
    rows = trials["rows"]
    if not rows or not policies:
        return {"status": "insufficient_support"}
    splits: dict[str, set[str]] = defaultdict(set)
    keys: set[tuple[Any, ...]] = set()
    for r in rows:
        key = (r["split"], r["repo"], r["task"], r["noise"], r["seed"], r["policy"])
        if (
            key in keys
            or r.get("baseline_exit") not in (0, 1)
            or r.get("candidate_exit") not in (0, 1)
            or r.get("kind") not in ("bug", "feature")
            or r.get("noise") not in ("relevant", "noisy")
            or r["policy"] not in policies
            or r["split"] not in ("dev", "holdout")
            or any(type(r.get(k)) is not int for k in ("baseline_exit", "candidate_exit", "seed"))
            or any(
                not isinstance(r.get(k), str) or not r[k]
                for k in (
                    "repo",
                    "task",
                    "revision",
                    "model",
                    "history_hash",
                    "test_hash",
                    "kind",
                    "noise",
                )
            )
        ):
            raise OfflineRSIError("invalid or duplicate paired trial")
        for k in ("baseline_tokens", "candidate_tokens", "add_delta_ms", "search_delta_ms"):
            if type(r.get(k)) not in (int, float) or not (-1e12 < r[k] < 1e12):
                raise OfflineRSIError("invalid paired trial budget")
        if min(r["candidate_tokens"], r["baseline_tokens"]) < 0:
            raise OfflineRSIError("negative token count")
        keys.add(key)
        splits[r["split"]].add(r["repo"])
    if len({r["model"] for r in rows}) != 1:
        raise OfflineRSIError("all arms must use the same frozen answer model")
    if splits["dev"] & splits["holdout"]:
        raise OfflineRSIError("training and held-out repositories overlap")
    mismatched = _pairing_mismatches(rows)
    if mismatched:
        return {
            "status": "insufficient_support",
            "missing_support": ["pairing_integrity"],
            "pairing_mismatch": mismatched,
            "trials_hash": digest(trials),
        }
    frozen = trials.get("frozen_holdout") or []
    gaps = _frozen_task_gaps(rows, frozen)
    if gaps:
        return {
            "status": "insufficient_support",
            "missing_support": ["frozen_task_missing"],
            "frozen_task_missing": gaps,
            "trials_hash": digest(trials),
        }
    dev = [r for r in rows if r["split"] == "dev"]
    tasks = {
        (
            r["repo"],
            r["task"],
            r["noise"],
            r["seed"],
            r["model"],
            r["revision"],
            r["history_hash"],
            r["test_hash"],
            r["baseline_exit"],
            r["baseline_tokens"],
        )
        for r in dev
    }
    if not tasks or len(dev) != len(tasks) * len(policies):
        return {"status": "insufficient_support"}
    chosen = max(
        sorted(policies, key=lambda p: (p != "fixed", p)),
        key=lambda p: statistics.mean(_delta(r) for r in dev if r["policy"] == p),
    )
    holdout = [r for r in rows if r["policy"] == chosen and r["split"] == "holdout"]
    slices = {(r["kind"], r["noise"] == "relevant") for r in holdout}
    if not {(kind, level) for kind in ("bug", "feature") for level in (True, False)} <= slices:
        return {"status": "insufficient_support"}
    cells: dict[tuple[str, str, int], set[str]] = defaultdict(set)
    for row in holdout:
        cells[(row["repo"], row["task"], row["seed"])].add(row["noise"])
    if any(levels != {"relevant", "noisy"} for levels in cells.values()):
        return {"status": "insufficient_support"}
    slices_report = {}
    for kind in ("bug", "feature"):
        for noise in ("relevant", "noisy"):
            cell = [r for r in holdout if (r["kind"], r["noise"]) == (kind, noise)]
            deltas = [_delta(r) for r in cell]
            slices_report[f"{kind}/{noise}"] = {
                "rescued": deltas.count(1),
                "harmed": deltas.count(-1),
                "unchanged": deltas.count(0),
                "paired": len(cell),
            }
    lower = _lower(holdout)
    guard, noisy_guard = (
        _lower([r for r in holdout if (r["kind"], r["noise"]) == ("feature", level)])
        for level in ("relevant", "noisy")
    )
    noisy_bug = _lower([r for r in holdout if (r["kind"], r["noise"]) == ("bug", "noisy")])
    relevant_bug = _lower([r for r in holdout if (r["kind"], r["noise"]) == ("bug", "relevant")])
    if (
        lower is None
        or guard is None
        or noisy_guard is None
        or noisy_bug is None
        or relevant_bug is None
    ):
        bounds = {
            "overall": lower,
            "feature/relevant": guard,
            "feature/noisy": noisy_guard,
            "bug/noisy": noisy_bug,
            "bug/relevant": relevant_bug,
        }
        return {
            "status": "insufficient_support",
            "chosen": chosen,
            "slices": slices_report,
            "missing_support": [name for name, bound in bounds.items() if bound is None],
            "trials_hash": digest(trials),
        }
    budgets = all(
        abs(r["candidate_tokens"] - r["baseline_tokens"]) <= 0.05 * r["baseline_tokens"]
        and r["add_delta_ms"] <= 100
        and r["search_delta_ms"] <= 150
        for r in holdout
    )
    bug_net = sum(_delta(row) for row in holdout if row["kind"] == "bug")
    result: dict[str, Any] = {
        "status": "rejected",
        "chosen": chosen,
        "bug_net": bug_net,
        "lower": lower,
        "feature_lower": guard,
        "noisy_feature_lower": noisy_guard,
        "noisy_bug_lower": noisy_bug,
        "bug_relevant_lower": relevant_bug,
        "noisy_bug_regression_limit": NOISY_BUG_REGRESSION_LIMIT,
        "feature_regression_limit": FEATURE_REGRESSION_LIMIT,
        "bug_relevant_regression_limit": BUG_RELEVANT_REGRESSION_LIMIT,
        "frozen_manifest_expected": len(frozen),
        "slices": slices_report,
        "paired": len(holdout),
        "trials_hash": digest(trials),
    }
    if (
        bug_net > 0
        and lower > 0
        and min(guard, noisy_guard) >= -FEATURE_REGRESSION_LIMIT
        and noisy_bug >= -NOISY_BUG_REGRESSION_LIMIT
        and relevant_bug >= -BUG_RELEVANT_REGRESSION_LIMIT
        and budgets
    ):
        policy = asdict(policies[chosen].search)
        result.update(status="released", policy=policy, version=digest(policy))
    return result


def load_frozen(path: str) -> RetrievalPolicy:
    """校验本地发布件的状态和策略指纹。"""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf8"))
        if raw["status"] != "released" or digest(raw["policy"]) != raw["version"]:
            raise OfflineRSIError("invalid frozen release")
        return RetrievalPolicy(RetrievalPolicy.from_dict(raw["policy"]).search, raw["version"])
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise OfflineRSIError("cannot load frozen release") from exc


def main() -> None:
    """生成可审计的门禁报告，通过时同时包含策略。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = evaluate(json.loads(args.trials.read_text(encoding="utf8")))
    tmp = args.output.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2), encoding="utf8")
    tmp.replace(args.output)


if __name__ == "__main__":
    main()
