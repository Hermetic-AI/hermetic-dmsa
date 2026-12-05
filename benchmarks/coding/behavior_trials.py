"""在固定开发题上拆分历史回调、函数返回关系和候选重放的贡献。"""

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.behavior_history import check_outcome, discover, eligible, receipt
from benchmarks.coding.chain_http import _http
from benchmarks.coding.chain_trials import _budget
from benchmarks.coding.operation_edit_trials import RESULTS
from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_replay import BUDGET, codec, digest
from benchmarks.coding.public_solver import version
from benchmarks.coding.source_read_trials import read_window, write
from benchmarks.coding.test_execution_read import pointer
from benchmarks.coding.test_history_trials import solve_and_judge
from dmsa.errors import DMSAError
from dmsa.memory import SourceRead

ARMS = ("baseline", "masked", "callbacks", "returns", "checked")
FACTORIAL = ("padding", "location", "behavior", "combined")


def _delivered(turns, case, pair, node, details, tok):
    body = receipt(node, pair, include_keys=details)
    rid = digest(body)
    added = {
        "request_id": rid,
        "session_id": "ancestor-replay",
        "messages": [{"role": "tool", "content": body}],
    }
    with tempfile.TemporaryDirectory() as tmp:
        raw, _, _ = _http([*turns, added], case, 2, Path(tmp))
    head = raw.partition("[request=")[0]
    match = re.search(r"^behavior=.+?$(?:\n(?!entry=)[^\n]+)*", head, re.M)
    if not match or match[0] not in _budget(tok, raw):
        raise DMSAError("complete behavioral receipt did not reach the competition search window")
    return match[0], {"tool_message": body, "request_id": rid, "delivered": match[0]}


def _windows(tok, base, notes):
    """三组使用完全相同的旧历史前缀，空白对照预留同样的位置。"""
    retained = []
    for line in base.rstrip().splitlines():
        proposed = "\n".join([*retained, line])
        if any(len(tok.encode(note + "\n" + proposed).ids) > BUDGET for note in notes):
            break
        retained.append(line)
    prefix = "\n".join(retained)
    small, large = [read_window(tok, note + "\n" + prefix) for note in notes]
    return dict(zip(ARMS, (base, read_window(tok, prefix), small, large, large), strict=True))


def _factorial(note, tok):
    head, position, change, control = note.splitlines()[:4]
    if not (head.startswith("behavior=") and position.startswith("test=")):
        raise DMSAError("missing cited test or behavior in Search")
    ref = head.rsplit(" @", 1)[1]
    return {
        arm: read_window(tok, text)
        for arm, text in zip(
            FACTORIAL,
            (
                "",
                position + " @" + ref,
                "\n".join((head, change, control)),
                "\n".join((head, position, change, control)),
            ),
            strict=True,
        )
    }


def prepare(lab, items, plan, tok, *, factorial=False):
    """冻结每道开发题的源码窗口、五组历史输入和候选检查依据。"""
    frozen, stages = [], []
    for item, old in zip(items, plan, strict=True):
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        prior = old["arms"]["observed"]
        base = prior["evidence"]
        evidence = dict.fromkeys(FACTORIAL if factorial else ARMS, base)
        stage = {
            "task": case["task"],
            "parent": case["revision"],
            "query": case["query"],
            "status": "no_matching_driver",
        }
        expected = None
        if eligible(repo, case["query"]):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(repo, case["revision"], root)
                source = pointer(root, base)
            if not source:
                stage["status"] = "no_delivered_historical_test"
            else:
                node = source[0]
                audit, pair = discover(repo, case["revision"], node)
                stage.update(discovery=audit, status="no_stable_historical_difference")
                if pair:
                    notes, live = [], []
                    for details in (False,) if factorial else (False, True):
                        note, meta = _delivered(item["history"], case, pair, node, details, tok)
                        notes.append(note)
                        live.append(meta)
                    evidence = (
                        _factorial(notes[0], tok) if factorial else _windows(tok, base, notes)
                    )
                    expected = pair[0]["observation"]["callbacks"]
                    stage.update(status="delivered", http=live)
        if any(len(tok.encode(v).ids) != BUDGET for v in evidence.values()):
            raise DMSAError("unequal memory window")
        frozen.append(
            {
                "task": case["task"],
                "revision": case["revision"],
                "reads": prior["reads"],
                "evidence": evidence,
                "expected": expected,
            }
        )
        stages.append(stage)
    return frozen, stages


def _check(root, expected):
    try:
        return check_outcome(root, expected)
    except (DMSAError, subprocess.TimeoutExpired) as exc:
        return "candidate could not complete the previously runnable probe: " + str(exc)[:350]


def _calibrate(lab, items, frozen):
    """解题结束后用原始父版与上游修复校准检查器，单列结果。"""
    checks = []
    for item, spec in zip(items, frozen, strict=True):
        if not spec["expected"]:
            continue
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        row = {"task": case["task"]}
        for label, revision in (("parent", case["revision"]), ("upstream", case["task"])):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(repo, revision, root)
                # 环境错误冒泡，不能算作成功识别了父版本的行为差异。
                row[label] = check_outcome(root, spec["expected"])
        checks.append(row)
    return checks


def run(lab, previous, scratch, output, *, factorial=False):
    """核对往轮指纹，在相同预算下解题并独立判定每份答案。"""
    r6 = json.loads((RESULTS / "public-test-history-transfer.json").read_bytes())
    r8 = json.loads((RESULTS / "public-operation-edit.json").read_bytes())
    items = json.loads((lab / "plans" / (r6["plan_sha256"] + ".json")).read_bytes())
    prior = json.loads((previous / "plans" / (r8["plan"] + ".json")).read_bytes())
    model, tok = version(), codec()
    if (
        digest(items) != r6["plan_sha256"]
        or digest(prior) != r8["plan"]
        or (not factorial and model != r8["model"])
        or [c["case"]["task"] for c in items] != [r["task"] for r in prior]
    ):
        raise DMSAError("previous tasks, read plan or model do not match")
    arms = FACTORIAL if factorial else ARMS
    frozen, stages = prepare(lab, items, prior, tok, factorial=factorial)
    fingerprint = digest(frozen)
    write(scratch / "plans" / (fingerprint + ".json"), frozen)
    rows = []
    for item, spec in zip(items, frozen, strict=True):
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        reads = [
            SourceRead(**{**r, "lines": tuple(r["lines"])}) if r else None for r in spec["reads"]
        ]
        for repeat in range(2):
            for arm in arms if not repeat else reversed(arms):
                expected = spec["expected"]
                gate = (
                    BehaviorCheck(lambda root, exp=expected: _check(root, exp))
                    if arm == "checked" and expected
                    else None
                )
                evidence = spec["evidence"][arm]
                answer = solve_and_judge(
                    repo,
                    item,
                    evidence,
                    model,
                    scratch / "answers" / str(repeat),
                    reads,
                    tok,
                    scoped=True,
                    audit=True,
                    behavior=gate,
                )
                rows.append(
                    {
                        "repo": repo.name,
                        "task": case["task"],
                        "repeat": repeat,
                        "arm": arm,
                        "evidence_hash": digest(evidence),
                        "read_hash": digest(spec["reads"]),
                        "test_nodes": case["nodes"],
                        "guard_nodes": item["guards"],
                        **answer,
                    }
                )
    write(
        output,
        {
            "model": model,
            "prior_model": r8["model"],
            "prior_plan": r8["plan"],
            "plan": fingerprint,
            "memory_tokens": BUDGET,
            "arms": arms,
            "source_tokens": BUDGET,
            "output_limits": [256, 256],
            "stages": stages,
            "postsolve_calibration": _calibrate(lab, items, frozen),
            "rows": rows,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("lab", "previous", "scratch", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--factorial", action="store_true")
    args = parser.parse_args()
    run(
        args.lab.resolve(),
        args.previous.resolve(),
        args.scratch.resolve(),
        args.output.resolve(),
        factorial=args.factorial,
    )
