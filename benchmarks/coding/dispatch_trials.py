"""在冻结的 bidict 父版上分别改变补读位置和编辑格式，用独立裁判测量作用。"""

import argparse
import json
import re
import tempfile
from dataclasses import asdict
from pathlib import Path

from benchmarks.coding.contract_transfer import capture
from benchmarks.coding.operation_edit_trials import RESULTS
from benchmarks.coding.public_cases import checkout, independent_tests, verify
from benchmarks.coding.public_localization import gold_spans
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import excerpts, package_files, version
from benchmarks.coding.source_read_trials import read_window, write
from benchmarks.coding.test_execution_read import probe_family
from benchmarks.coding.test_history_trials import solve_and_judge
from dmsa.errors import DMSAError
from dmsa.memory import dispatch_receipts, read_dispatch, read_dispatch_branches


def prepare(repo, case, tok, evidence):
    """先追踪上一轮 Search 已交付的旧测试，再经正常 Add/Search 选择补读位置。"""
    revision, query = case["revision"], case["query"]
    audit = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        checkout(repo, revision, root)
        files = package_files(root, repo.name)
        shown = {
            p: set(map(int, re.findall(r"^(\d+)\|", s, re.M)))
            for p, s in excerpts(root, query, repo.name).items()
        }

        def collect(raw):
            note = re.search(
                r"^historical_test_doc=(\S+) source_message=([a-f0-9]{64})$",
                raw.partition("[request=")[0],
                re.M,
            )
            if not note or note[0] not in evidence:
                raise DMSAError("historical test anchor differs from frozen input")
            state, samples = probe_family(root, note[1], files)
            if state != "observed":
                raise DMSAError("parent trace unavailable: " + state)
            receipts = dispatch_receipts(
                revision,
                note[2],
                note[1],
                files,
                {key: v["edges"] for key, v in samples.items()},
                {key: v["lines"] for key, v in samples.items()},
            )
            audit.update(
                node=note[1],
                parameters=sorted(samples),
                trace_hash=digest(samples),
                receipts=receipts,
            )
            return receipts

        summary, raw = capture(repo, revision, query, followup=collect)
        prefix = raw.partition("[request=")[0]
        audit.update(revision=revision, history_hash=summary["history_hash"], search_header=prefix)
        windows = {"base": ()}
        for arm in ("dispatch", "helper"):
            read = read_dispatch(
                raw,
                revision,
                files,
                shown,
                query,
                prefer_helper=arm == "helper",
                token_count=lambda text: len(tok.encode(text).ids),
            )
            if not read or read.path in shown:
                raise DMSAError("no evidenced missing source file reached reader for " + arm)
            windows[arm] = (read,)
        windows["branches"] = read_dispatch_branches(
            raw, revision, files, shown, token_count=lambda text: len(tok.encode(text).ids)
        )
        if not windows["branches"]:
            raise DMSAError("no grounded alternate callsites in parent")
        return windows, {p: sorted(rows) for p, rows in shown.items()}, audit


def run(prior, lab, output):
    """复用相同历史、裁判和首稿预算；模型生成后才核对上游改动位置。"""
    old = json.loads((RESULTS / "public-ordered-equality.json").read_bytes())
    plan = json.loads((prior / "plans" / (old["plan"] + ".json")).read_bytes())
    model = version()
    if digest(plan) != old["plan"] or model != plan["model"]:
        raise DMSAError("frozen plan or model changed")
    case = plan["case"]
    repo = prior / "sources" / case["repo"]
    evidence = plan["evidence"]["test_doc"]
    tok = codec()
    windows, shown, audit = prepare(repo, case, tok, evidence)
    reads = {
        key: read_window(tok, "\n".join(r.text for r in value)) for key, value in windows.items()
    }
    if {len(tok.encode(s).ids) for s in [evidence, *reads.values()]} != {256}:
        raise DMSAError("context window budget mismatch")
    inputs = {
        "old_plan": old["plan"],
        "model": model,
        "task": case["task"],
        "revision": case["revision"],
        "query": case["query"],
        "history": evidence,
        "extra": reads,
        "read": {k: [asdict(r) for r in v] for k, v in windows.items()},
        "shown_hash": digest(shown),
        "guards": plan["guards"],
        "memory_tokens": 256,
        "source_tokens": 256,
        "output_tokens": 512,
        "audit": audit,
    }
    write(lab / "plans" / (digest(inputs) + ".json"), inputs)
    rows = []
    arms = [(src, fmt) for fmt in ("ranges", "statements") for src in windows]
    for repeat in range(2):
        for src, fmt in arms if not repeat else reversed(arms):
            baseline = src == "base" and fmt == "ranges"
            cache = (prior / "fresh-answers" if baseline else lab / "answers") / str(repeat)
            result = solve_and_judge(
                repo,
                {"case": case, "guards": plan["guards"]},
                evidence,
                model,
                cache,
                [*windows[src], None, None][:2],
                tok,
                first_limit=512,
                scoped=False,
                audit=True,
                statement_edits=fmt == "statements",
                target_summary=True,
                cited_parent_node=audit["node"],
            )
            ref = next(
                r
                for r in old["rows"]
                if r["repeat"] == repeat and r["arm"] == "test_doc" and r["first_limit"] == 512
            )
            if baseline and result["prompt_hashes"] != ref["prompt_hashes"]:
                raise DMSAError("baseline differs from preceding round")
            rows.append(
                {
                    "source": src,
                    "format": fmt,
                    "repeat": repeat,
                    "history_hash": digest(evidence),
                    "source_window_hash": digest(reads[src]),
                    **result,
                }
            )
    # 只在冻结、解答和盲评后读取上游补丁范围。
    hunks = gold_spans(repo, case)
    visibility = []
    for path, span in hunks:
        before = set(shown.get(path, ()))
        visibility.append(
            {
                "path": path,
                "first": span.start,
                "last": span.stop - 1,
                "baseline": bool(before.intersection(span)),
                **{
                    key: bool(
                        before.intersection(span)
                        or any(
                            read.path == path
                            and set(range(read.first, read.first + len(read.lines))).intersection(
                                span
                            )
                            for read in values
                        )
                    )
                    for key, values in windows.items()
                    if values
                },
            }
        )
    calibration = verify(repo, case)
    if calibration["status"] != "ready":
        raise DMSAError("judge calibration failed")
    base: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        checkout(repo, case["revision"], root)
        parent_exit, _ = independent_tests(
            repo, case["task"], root, case["nodes"], case_outcomes=base
        )
    if parent_exit != calibration["base"]:
        raise DMSAError("pristine parent did not reproduce")
    for row in rows:
        current = row.pop("target_cases")
        if (
            not base
            or current.keys() != base.keys()
            or "skipped" in {*base.values(), *current.values()}
        ):
            raise DMSAError("incomplete matched upstream case outcomes")
        row["recovered"] = sorted(n for n in base if base[n] == "failed" and current[n] == "passed")
        row["regressed"] = sorted(n for n in base if base[n] == "passed" and current[n] == "failed")
    write(
        output,
        {
            "plan": digest(inputs),
            "inputs": inputs,
            "rows": rows,
            "postsolve_hunks": visibility,
            "calibration": calibration,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("prior", "lab", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(args.prior.resolve(), args.lab.resolve(), args.output.resolve())
