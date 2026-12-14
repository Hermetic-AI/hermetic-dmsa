"""在既有公开题上冻结此前有对有错的基线，按单一变量对照证据、补读与输出预算。"""

import argparse
import json
import tempfile
from pathlib import Path

from benchmarks.coding.chain_outcomes import ablation_outcomes
from benchmarks.coding.chain_read import targeted
from benchmarks.coding.chain_trials import _budget, _http
from benchmarks.coding.public_cases import checkout, independent_tests, test_nodes
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import MODEL, solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError
from dmsa.gradient.release import evaluate
from dmsa.memory import SourceRead

# 带一次已知成功和多个失败的调试子集；另外 14 道题全部接受单判别器开关对照。
FACTORIAL = {"ca892b3", "673e010", "5761bea", "815c34f"}
POLICIES = {"fixed": (0.0, 0.0), "named": (1.0, 0.0), "observed": (0.0, 1.0)}
RESULTS = Path(__file__).resolve().parents[1] / "results"


def load(path):
    """读取冻结回执。"""
    return json.loads(path.read_bytes())


def parents(repo, case, root, audit=None):
    """在父版本中预检一组既有测试，验收和解题分开。

    ``audit`` 给定时记录预检明细（``candidates`` 候选旧测试数、``precheck_exit``
    预检退出码），供调用方区分「确无旧测试」与「旧测试存在但环境异常」。
    """
    nodes = []
    for path in sorted({n.split("::")[0] for n in case["nodes"]}):
        source = root / path
        if source.is_file():
            candidates = [path + "::" + n for n in test_nodes(source.read_bytes())]
            nodes.extend(n for n in candidates if n not in case["nodes"])
    # 使用固定小样本，排除预先就红的旧测试。
    chosen = sorted(nodes)[:3]
    if audit is not None:
        audit["candidates"] = len(nodes)
    if not chosen:
        return []
    code, _ = independent_tests(repo, case["revision"], root, chosen)
    if audit is not None:
        audit["precheck_exit"] = code
    if code == 0:
        return chosen
    return [n for n in chosen if independent_tests(repo, case["revision"], root, [n])[0] == 0]


def frozen_reads(root, points):
    """按上轮实际送入提示的行号重建读点，忽略上轮答案和补丁。"""
    reads = []
    for p in points:
        lines = (root / p["path"]).read_text("utf8").splitlines()
        reads.append(
            SourceRead(
                p["path"],
                p["first"],
                tuple(lines[p["first"] - 1 : p["last"]]),
                "frozen",
                p["symbol"],
            )
        )
    return [*reads, None, None][:2]


def build_plan(labs, model):
    """按冻结回执重建题目、历史与读点清单；模型指纹必须与回执一致。"""
    plan = []
    for lab, filename, split in zip(
        labs, ("public-chain-repair", "public-chain-confirmation"), ("dev", "holdout"), strict=True
    ):
        source = load(RESULTS / (filename + ".json"))
        if source["model"] != model:
            raise DMSAError("different model from frozen baseline")
        for old in source["receipts"]:
            if old["split"] != "holdout" or old["arm"] != "entry":
                continue
            project, ref, noise = old["repo"], old["task"][:7], old["noise"]
            name = project + "-" + ref + ".json"
            case = load(lab / "verified" / name)
            good, bad = load(lab / "history" / name)
            turns = sorted(good + (bad if noise == "noisy" else []), key=lambda t: -t["order"])
            plan.append(
                {
                    "project": project,
                    "task": case["task"],
                    "noise": noise,
                    "split": split,
                    "previous_pass": old["test_exit"] == 0,
                    "history_hash": digest(turns),
                    "revision": case["revision"],
                    "tests": case["nodes"],
                    "previous_points": old["read_points"],
                    "factorial": ref in FACTORIAL,
                }
            )
    return plan


def run(labs, dest, answer_cache=None):
    """先冻结全部题目与实验臂，再独立运行每组的上游测试。"""
    model, tok = version(), codec()
    cache = answer_cache or labs[0] / "cache"
    records, gates = [], []
    plan = build_plan(labs, model)
    plan_hash = digest([model, plan, POLICIES, sorted(FACTORIAL)])
    manifest = labs[0] / "frozen-ablation" / (plan_hash + ".json")
    if not manifest.exists():
        write(manifest, {"model": model, "plan": plan})
    elif load(manifest) != {"model": model, "plan": plan}:
        raise DMSAError("frozen replay manifest changed")
    for item in plan:
        lab = labs[int(item["split"] == "holdout")]
        repo = lab / "sources" / item["project"]
        name = repo.name + "-" + item["task"][:7] + ".json"
        case = load(lab / "verified" / name)
        good, bad = load(lab / "history" / name)
        turns = sorted(good + (bad if item["noise"] == "noisy" else []), key=lambda t: -t["order"])
        if (
            digest(turns) != item["history_hash"]
            or case["nodes"] != item["tests"]
            or case["revision"] != item["revision"]
        ):
            raise DMSAError("frozen inputs changed during replay")
        variants = {}
        for arm in [*POLICIES, *(["pair"] if item["factorial"] else [])]:
            weights = POLICIES.get(arm, (0.0, 0.0))
            trace = {}
            with tempfile.TemporaryDirectory() as tmp:
                raw, ms, latency = _http(
                    turns,
                    case,
                    2 if arm == "pair" else 1,
                    Path(tmp),
                    diagnostic=weights[0],
                    observation=weights[1],
                    trace=trace,
                )
            variants[arm] = _budget(tok, raw), trace, ms, latency
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(repo, case["revision"], root)
            old_nodes = parents(repo, case, root)
            base_reads = frozen_reads(root, item["previous_points"])
            if item["factorial"]:
                guided, audit = targeted(
                    root, repo.name, case["query"], variants["pair"][0], 2, tok
                )
        arms = [(a, a, base_reads, 256, {}) for a in POLICIES]
        if item["factorial"]:
            arms.extend(
                [
                    ("pair_text", "pair", base_reads, 256, {}),
                    ("pair_read", "fixed", guided, 256, audit),
                    ("pair_both", "pair", guided, 256, audit),
                    ("first384", "fixed", base_reads, 384, {}),
                    ("first512", "fixed", base_reads, 512, {}),
                ]
            )
        base = None
        for arm, view, reads, limit, read_trace in arms:
            evidence, diag, ms, latency = variants[view]
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(repo, case["revision"], root)
                result = solve(
                    root,
                    case["query"],
                    repo.name,
                    evidence,
                    model,
                    cache,
                    extra=reads[0],
                    second=reads[1],
                    read_window=lambda s: read_window(tok, s),
                    repair=True,
                    first_limit=limit,
                )
                old_exit = (
                    independent_tests(repo, case["revision"], root, old_nodes)[0]
                    if old_nodes
                    else None
                )
                code, detail = judge(repo, case, root, result["edit_status"])
                if old_exit not in (None, 0, 1):
                    raise DMSAError("unscorable existing tests: " + str(old_nodes))
                if code not in (0, 1):
                    raise DMSAError(f"unscorable {repo.name}/{item['task']} {arm}: " + detail)
            row = {
                **result,
                "repo": repo.name,
                "task": case["task"],
                "kind": case["kind"],
                "noise": item["noise"],
                "arm": arm,
                "trace": diag,
                "read_trace": read_trace,
                "answer_hashes": [
                    digest(load(cache / (k + ".json"))["response"]) for k in result["prompt_hashes"]
                ],
                "old_nodes": old_nodes,
                "old_exit": old_exit,
                "test_exit": code,
                "pass": code == 0 and old_exit in (0, None),
                "visible_hash": digest(evidence),
                "source_hash": digest([r.text for r in reads if r]),
                "add_ms": ms,
                "search_ms": latency,
            }
            if base is None:
                base = row
            row["visible_changed"] = row["visible_hash"] != base["visible_hash"]
            row["source_changed"] = row["source_hash"] != base["source_hash"]
            row["outcome"] = (
                "unchanged"
                if row["pass"] == base["pass"]
                else "rescued"
                if row["pass"]
                else "harmed"
            )
            records.append(row)
            if arm in POLICIES:
                gates.append(
                    {
                        "policy": arm,
                        "repo": repo.name,
                        "split": item["split"],
                        "kind": case["kind"],
                        "task": case["task"],
                        "noise": item["noise"],
                        "model": model,
                        "revision": case["revision"],
                        "history_hash": item["history_hash"],
                        "seed": 42,
                        "test_hash": digest([case["nodes"], old_nodes]),
                        "baseline_exit": int(not base["pass"]),
                        "candidate_exit": int(not row["pass"]),
                        "baseline_tokens": base["input_tokens"] + base["output_tokens"],
                        "candidate_tokens": row["input_tokens"] + row["output_tokens"],
                        "add_delta_ms": ms - base["add_ms"],
                        "search_delta_ms": latency - base["search_ms"],
                    }
                )
    policies = {
        a: {"history_chain": 1, "diagnostic_weight": x, "observation_weight": y}
        for a, (x, y) in POLICIES.items()
    }
    groups = ablation_outcomes(records, FACTORIAL)
    gate = evaluate({"policies": policies, "rows": gates})
    write(
        dest,
        {
            "cohort": "retrospective public replay",
            "plan_sha256": plan_hash,
            "model": model,
            "model_name": MODEL,
            "plan": plan,
            "history_budget": 256,
            "source_budget": 256,
            "output_limit": 512,
            "cache_mode": "separate" if answer_cache else "historical",
            "groups": groups,
            "retrospective_gate": gate,
            "rows": records,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("confirmation", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--answer-cache", type=Path)
    args = parser.parse_args()
    run([args.pilot.resolve(), args.confirmation.resolve()], args.output, args.answer_cache)
