"""冻结三种等预算补读方案，再用同一个本地解题器执行上游测试。"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET, codec, digest, window
from benchmarks.coding.public_solver import excerpts, package_files, solve, version
from dmsa.errors import DMSAError
from dmsa.memory import SourceRead, SourceReader
from dmsa.observability.logging import get_logger

ARMS = ("query_blank", "query_memory", "guided_memory")


def write(path: Path, value: dict) -> None:
    """原子保存单个结果。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as tmp:
        json.dump(value, tmp, ensure_ascii=False, indent=2)
    Path(tmp.name).replace(path)


def route(reader, query, evidence, seen, tokenizer, timings) -> dict | None:
    """只给读取器可见的问题、证据和行号。"""
    started = perf_counter()
    result = reader.read(query, evidence, seen, token_count=lambda s: len(tokenizer.encode(s).ids))
    timings.append((perf_counter() - started) * 1000)
    return asdict(result) if result else None


def frozen_plan(lab: Path, output: Path) -> dict:
    """以父提交与旧实验已经交付的证据冻结全部读点。"""
    tokenizer = codec()
    model = version()
    previous = json.loads((lab / "candidate.json").read_text("utf8"))
    if model != previous["model"]:
        raise DMSAError("local answer model differs from the previous round")
    manifest = Path(__file__).parents[1] / "results/public-code-cycle2.json"
    cases = []
    costs: dict[str, list[float]] = {"build_ms": [], "query_ms": [], "guided_ms": []}
    for case in json.loads(manifest.read_text("utf8"))["upstream_tasks"]:
        project = case["repo"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(lab / "sources" / project, case["revision"], root)
            surface = excerpts(root, case["query"], project)
            seen = {
                p: {int(n) for n in re.findall(r"^(\d+)\|", v, re.M)} for p, v in surface.items()
            }
            started = perf_counter()
            reader = SourceReader(package_files(root, project))
            costs["build_ms"].append((perf_counter() - started) * 1000)

            query_read = route(reader, case["query"], "", seen, tokenizer, costs["query_ms"])
            levels = {}
            for level in ("relevant", "noisy"):
                origin = lab / "paired-v2" / case["split"] / project / case["task"] / level
                old = [
                    json.loads((origin / (n + ".json")).read_text("utf8"))
                    for n in ("fixed", "none")
                ]
                for record in old:
                    if (
                        record["status"] != "ok"
                        or record["model"] != model
                        or record["query"] != case["query"]
                        or record["revision"] != case["revision"]
                        or record["task"] != case["task"]
                        or record["test_nodes"] != case["nodes"]
                    ):
                        raise DMSAError("source receipt disagrees with the frozen task")
                fixed, blank = old
                levels[level] = {
                    "memory": fixed["evidence"],
                    "blank": blank["evidence"],
                    "prior_memory_exit": fixed["test_exit"],
                    "prior_blank_exit": blank["test_exit"],
                    "history": fixed["history_hash"],
                    "guided": route(
                        reader,
                        case["query"],
                        fixed["evidence"],
                        seen,
                        tokenizer,
                        costs["guided_ms"],
                    ),
                }
            cases.append(
                {
                    **{
                        k: case[k]
                        for k in ("repo", "split", "kind", "task", "revision", "query", "nodes")
                    },
                    "shown": {p: sorted(lines) for p, lines in seen.items()},
                    "query_read": query_read,
                    "levels": levels,
                }
            )
    # Tuple/list values have the same JSON representation; compare by canonical hash.
    sealed = {"model": model, "read_budget": BUDGET, "reads": 1, "cases": cases}
    path = output / "plan.json"
    if path.exists() and digest(json.loads(path.read_text("utf8"))) != digest(sealed):
        raise DMSAError("this experiment directory already holds a different frozen plan")
    write(path, sealed)
    write(output / "reader-costs.json", {"plan": digest(sealed), **costs})
    return sealed


def read_for(case: dict, level: dict, arm: str) -> SourceRead | None:
    """还原已冻结的当前源码窗口。"""
    item = level["guided"] if arm == "guided_memory" else case["query_read"]
    return SourceRead(**{**item, "lines": tuple(item["lines"])}) if item else None


def read_window(tokenizer, text: str) -> str:
    """让分隔符和占位一起恰占 256 token，完整保留原文。"""
    size = len(tokenizer.encode(text).ids)
    if size > BUDGET:
        raise DMSAError("read exceeded the frozen budget")
    for candidate in (window(tokenizer, text), text + " ." * (BUDGET - size)):
        if candidate.startswith(text) and len(tokenizer.encode(candidate).ids) == BUDGET:
            return candidate
    raise DMSAError("could not pad without changing the visible source")


def evaluate(lab: Path, output: Path, plan: dict) -> None:
    """每个实验臂从干净父提交开始，答案生成后覆盖并执行上游测试。"""
    tokenizer = codec()
    model = version()
    if model != plan["model"] or plan["read_budget"] != BUDGET:
        raise DMSAError("model differs from the frozen plan")
    plan_id = digest(plan)
    log = get_logger(__name__)

    def pad(text: str) -> str:
        return read_window(tokenizer, text)

    for case in plan["cases"]:
        src = lab / "sources" / case["repo"]
        for noise, level in case["levels"].items():
            for arm in ARMS:
                dest = output / "receipts" / case["repo"] / case["task"] / noise / (arm + ".json")
                if dest.exists():
                    saved = json.loads(dest.read_text("utf8"))
                    if saved["plan"] != plan_id:
                        raise DMSAError("stored result refers to a different plan")
                    if saved["test_exit"] in (0, 1) and saved["supplement_tokens"] == BUDGET:
                        continue
                evidence = level["blank"] if arm == "query_blank" else level["memory"]
                extra = read_for(case, level, arm)
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    checkout(src, case["revision"], root)
                    result = solve(
                        root,
                        case["query"],
                        case["repo"],
                        evidence,
                        model,
                        output / "cache",
                        extra=extra,
                        read_window=pad,
                    )
                    code, detail = judge(src, case, root, result["edit_status"])
                write(
                    dest,
                    {
                        **result,
                        "plan": plan_id,
                        "test_exit": code,
                        "test_log": detail,
                        "supplement_tokens": len(
                            tokenizer.encode(pad(extra.text if extra else "")).ids
                        ),
                    },
                )
            log.info(
                "source read completed", project=case["repo"], task=case["task"][:7], noise=noise
            )


def main() -> None:
    """通过命令行分别生成冻结方案和运行真实模型。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stage", choices=("plan", "solve"), required=True)
    args = parser.parse_args()
    lab, out = args.lab.resolve(), args.output.resolve()
    if args.stage == "plan":
        frozen_plan(lab, out)
    else:
        evaluate(lab, out, json.loads((out / "plan.json").read_text("utf8")))


if __name__ == "__main__":
    main()
