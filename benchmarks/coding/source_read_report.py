"""对冻结读点做事后定位审计，并汇总独立上游测试。"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from benchmarks.coding.public_cases import PLATFORMDIRS_VERSION, git
from benchmarks.coding.public_localization import gold_spans
from benchmarks.coding.public_replay import digest
from benchmarks.coding.source_read_trials import ARMS, read_for, write
from dmsa.errors import DMSAError


@lru_cache(maxsize=128)
def base_lines(repo: Path, revision: str, path: str) -> list[str]:
    """取模型编辑前的原文，包含回放为 platformdirs 提供的构建文件。"""
    if git(repo, "ls-tree", "--name-only", revision, "--", path).strip():
        return git(repo, "show", revision + ":" + path).decode("utf8").splitlines()
    if repo.name == "platformdirs" and path == "src/platformdirs/version.py":
        return PLATFORMDIRS_VERSION.splitlines()
    raise DMSAError("missing edited source file in the base revision")


def changed_lines(edit: dict, lines: list[str]) -> set[int]:
    """只计内容发生变化的父版本行。插入归到本次编辑范围内相邻的行。"""
    first, last = edit["first"], edit["last"]
    before = lines[first - 1 : last]
    replacement = edit["replacement"]
    after = (replacement.rstrip("\n") + "\n").splitlines() if replacement else []
    changed = set()
    for tag, left, right, _, _ in SequenceMatcher(
        None, before, after, autojunk=False
    ).get_opcodes():
        if tag == "insert":
            changed.update({max(first, first + left - 1), min(last, first + left)})
        elif tag != "equal":
            changed.update(range(first + left, first + right))
    return changed


def counts(rows: list[dict], base: str, candidate: str) -> dict:
    """仅统计同条件下两个测试都正常完成的配对。"""
    pairs = [
        (r["exit"][base], r["exit"][candidate])
        for r in rows
        if r["exit"].get(base) in (0, 1) and r["exit"].get(candidate) in (0, 1)
    ]
    return {
        "pairs": len(pairs),
        "left_pass": sum(a == 0 for a, _ in pairs),
        "right_pass": sum(b == 0 for _, b in pairs),
        "rescued": pairs.count((1, 0)),
        "harmed": pairs.count((0, 1)),
        "unchanged": sum(a == b for a, b in pairs),
    }


def summarize(rows: list[dict]) -> dict:
    """区分源码是否可见、模型是否通过以及调整读点本身的净效果。"""
    return {
        "conditions": len(rows),
        "visible": {
            key: sum(bool(r["visible_hunks"][key]) for r in rows)
            for key in ("original", "query", "guided")
        },
        "extra_hits_on_previously_hidden": {
            key: sum(
                not r["visible_hunks"]["original"] and bool(r["visible_hunks"][key]) for r in rows
            )
            for key in ("query", "guided")
        },
        "guided_changed_lines": sum(r["different_read"] for r in rows),
        "applied_edit_at_upstream_hunk": {
            a: sum(r["edited_upstream"].get(a) is True for r in rows) for a in ARMS
        },
        "applied_edit_in_extra_source": {
            a: sum(r["edited_extra"].get(a) is True for r in rows) for a in ARMS
        },
        "prior_blank_vs_query_blank": counts(rows, "prior_blank", "query_blank"),
        "prior_memory_vs_guided": counts(rows, "prior_memory", "guided_memory"),
        "query_vs_guided_same_memory": counts(rows, "query_memory", "guided_memory"),
        "blank_vs_memory_same_query_read": counts(rows, "query_blank", "query_memory"),
        "blank_vs_guided": counts(rows, "query_blank", "guided_memory"),
        "real_prompt_mismatches_above_5pct": sum(r["prompt_mismatch"] is True for r in rows),
    }


def report(lab: Path, output: Path) -> dict:
    """测试补丁仅用于这里的审计，源码读取器与解题器均只接收父版本。"""
    plan = json.loads((output / "plan.json").read_text("utf8"))
    plan_id = digest(plan)
    rows = []
    prior_visibility = {
        (r["repo"], r["task"]): r
        for r in json.loads((lab / "source-visibility.json").read_text("utf8"))
    }
    for case in plan["cases"]:
        spans = gold_spans(lab / "sources" / case["repo"], case)
        base = {
            i
            for i, (path, span) in enumerate(spans)
            if set(case["shown"].get(path, [])).intersection(span)
        }
        old = prior_visibility[case["repo"], case["task"][:7]]
        if len(spans) != old["gold_hunks"] or len(base) != old["visible_hunks"]:
            raise DMSAError("original localization differs from the previous experiment")
        for noise, level in case["levels"].items():
            row = {k: case[k] for k in ("repo", "task", "kind", "split", "revision", "query")}
            row.update(
                noise=noise,
                gold_hunks=len(spans),
                visible_hunks={"original": len(base)},
                exit={
                    "prior_memory": level["prior_memory_exit"],
                    "prior_blank": level["prior_blank_exit"],
                },
                reads={},
                edited_extra={},
                edited_upstream={},
                applied_paths={},
                input_tokens={},
                edit_status={},
                prompt_hash={},
                read_tokens={},
            )
            for name, arm in (("query", "query_memory"), ("guided", "guided_memory")):
                extra = read_for(case, level, arm)
                covered = set(base)
                if extra:
                    first, last = extra.first, extra.first + len(extra.lines) - 1
                    if set(case["shown"].get(extra.path, [])).intersection(range(first, last + 1)):
                        raise DMSAError("supplement overlaps the original edit surface")
                    covered.update(
                        i
                        for i, (path, span) in enumerate(spans)
                        if path == extra.path and span.start <= last and span.stop > first
                    )
                    row["reads"][name] = {
                        "path": extra.path,
                        "first": first,
                        "last": last,
                        "symbol": extra.symbol,
                        "reason": extra.reason,
                    }
                else:
                    row["reads"][name] = None
                row["visible_hunks"][name] = len(covered)

            def location(read):
                return (read["path"], read["first"], read["last"]) if read else None

            row["different_read"] = location(row["reads"]["query"]) != location(
                row["reads"]["guided"]
            )
            for arm in ARMS:
                file = output / "receipts" / case["repo"] / case["task"] / noise / (arm + ".json")
                if file.exists():
                    saved = json.loads(file.read_text("utf8"))
                    if saved["plan"] != plan_id:
                        raise DMSAError("inconsistent solver receipt")
                    row["exit"][arm] = saved["test_exit"]
                    row["input_tokens"][arm] = saved["input_tokens"]
                    row["edit_status"][arm] = saved["edit_status"]
                    row["prompt_hash"][arm] = saved["prompt_hash"]
                    row["read_tokens"][arm] = saved["supplement_tokens"]
                    read = row["reads"]["guided" if arm == "guided_memory" else "query"]
                    edited = False
                    touched = False
                    modified = set()
                    if saved["edit_status"] == "edited":
                        answer = output / "cache" / (saved["prompt_hash"] + ".json")
                        changes = json.loads(json.loads(answer.read_text("utf8"))["response"])[
                            "edits"
                        ]
                        for e in changes:
                            changed = changed_lines(
                                e,
                                base_lines(
                                    lab / "sources" / case["repo"], case["revision"], e["file"]
                                ),
                            )
                            if changed:
                                modified.add(e["file"])
                            if (
                                read
                                and read["path"] == e["file"]
                                and changed.intersection(range(read["first"], read["last"] + 1))
                            ):
                                edited = True
                            if any(
                                path == e["file"] and changed.intersection(span)
                                for path, span in spans
                            ):
                                touched = True
                    row["edited_extra"][arm] = edited
                    row["edited_upstream"][arm] = touched
                    row["applied_paths"][arm] = sorted(modified)
            actual = list(row["input_tokens"].values())
            row["prompt_mismatch"] = (
                (max(actual) > 1.05 * min(actual)) if len(actual) == len(ARMS) else None
            )
            rows.append(row)
    complete = all(all(r["exit"].get(a) in (0, 1) for a in ARMS) for r in rows) and bool(rows)
    gains = {}
    for split in ("dev", "holdout"):
        group = [r for r in rows if r["split"] == split]
        gains[split] = summarize(group)
        for hit in (False, True):
            label = "previously_visible" if hit else "previously_hidden"
            gains[f"{split}/{label}"] = summarize(
                [r for r in group if bool(r["visible_hunks"]["original"]) == hit]
            )
        for kind in ("bug", "feature"):
            for level in ("relevant", "noisy"):
                gains[f"{split}/{kind}/{level}"] = summarize(
                    [r for r in group if r["kind"] == kind and r["noise"] == level]
                )
    costs_file = output / "reader-costs.json"
    timings = {}
    if costs_file.exists():
        costs = json.loads(costs_file.read_text("utf8"))
        if costs.pop("plan") != plan_id:
            raise DMSAError("reader timings refer to a different plan")
        timings = {
            key: {
                "samples": len(values),
                "p50": statistics.median(values),
                "p95": statistics.quantiles(values, n=100, method="inclusive")[94],
            }
            for key, values in costs.items()
            if len(values) >= 2
        }
    return {
        "reader_timing_ms": timings,
        "status": (
            "partial"
            if not complete
            else "budget_mismatch"
            if any(
                r["prompt_mismatch"]
                or any(n != plan["read_budget"] for n in r["read_tokens"].values())
                for r in rows
            )
            else "complete"
        ),
        "plan_sha256": plan_id,
        "model": plan["model"],
        "base_tasks": len(plan["cases"]),
        "conditions": len(rows),
        "actual_read_limit": 1,
        "source_token_limit": plan["read_budget"],
        "supplement_token_counts": dict(
            Counter(n for r in rows for n in r["read_tokens"].values())
        ),
        "slices": gains,
        "cases": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, report(args.lab.resolve(), args.run.resolve()))
