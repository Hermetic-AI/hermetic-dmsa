"""在新仓库的两个真实提交上固定首稿，只改变第二稿所见的失败证据。"""

import argparse
import ast
import tempfile
from pathlib import Path

from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.function_edit import statement_choices
from benchmarks.coding.public_cases import checkout, git
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import _generate, version
from benchmarks.coding.rollback_trials import suite
from benchmarks.coding.sequence_history import MODULE, TEST, function, prepare, samples, verdict
from benchmarks.coding.sequence_judge import judge_answers
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemoryValidationError

TASKS = {
    "interpose": "d2eba0374a452c2b18fe188b04527e22bda3548c",
    "accumulate": "a69f8a5c9d80b193fce84f5f126d09f4d3108338",
}
MODEL_HASH = "768323a705a0f33cd38def5caecee770759987902659a3fb948458ce163a62fa"
LIMIT = 256
RETRIES = ("retry_generic", "retry_evidence", "statement_generic", "statement_evidence")


def draft(repo, root, sources, response, case):
    """在临时副本上核验。拒绝或弃答均返回之前的工作树给下一稿。"""
    record, parent, baseline = case
    inspection = {}

    def check(stage):
        observed, runs = samples(stage, case_name)
        inspection.update(verdict(record, parent, baseline, observed, runs))
        if inspection["state"] == "verified":
            old = suite(repo, record.revision, stage, [record.node])
            if "failed" in old.values():
                inspection.update(
                    state="regressed_old_test", feedback="Cited parent test failed: " + record.node
                )
        return "" if inspection["state"] == "verified" else inspection["feedback"]

    case_name = record.node.rpartition("::test_")[2]
    gate = BehaviorCheck(check)
    status, why = gate.apply(root, sources, response)
    if any(row["status"] == "unavailable" for row in gate.attempts):
        raise DMSAError("cannot classify candidate: " + why)
    if status == "abstained":
        inspection.update(verdict(record, parent, baseline, parent, [baseline, baseline]))
    return {"application": status, "error": why, **inspection}


def retry_prompts(tok, prompt, first, *feedback, instruction=None):
    """填充完整请求到等长；各组保留首稿、源码和同一输出上限。"""
    prefix = prompt + "\nPrevious answer:\n" + first + "\nReplay result:\n"
    suffix = (
        instruction
        or "\nReturn one complete corrected edits object for the original source.\n/no_think"
    )

    def build(s, n):
        return prefix + s + " ." * n + suffix

    sizes = [len(tok.encode(build(s, 0)).ids) for s in feedback]
    target = max(sizes) + 1
    if target + LIMIT > 4096:
        raise DMSAError("retry would truncate frozen context")
    result = []
    for s, size in zip(feedback, sizes, strict=True):
        for n in range(max(0, target - size - 2), target - size + 4):
            text = build(s, n)
            if len(tok.encode(text).ids) == target:
                result.append(text)
                break
    if len(result) != len(feedback):
        raise DMSAError("cannot equalize retry context")
    return result


def evaluate(repo, cache, model, tok, plan, registrations, *, preserve=False):
    """全部回答先冻结，再用上游版本测各组提交和被拒绝的原始补丁。"""
    answers = {}
    observations = {}
    statement_arms = RETRIES[2:] + (("statement_preserve",) if preserve else ())
    retries = (*RETRIES[:2], *statement_arms)
    for i, (name, task) in enumerate(plan.items()):
        case = registrations[name]
        prompt = task["prompt"]
        h, raw = _generate(prompt, model, cache, LIMIT)
        turns = {"first": (h, raw)}

        def inspect(raw, task=task, case=case):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, task["revision"], root)
                return draft(repo, root, task["sources"], raw["response"], case)

        first = inspect(raw)
        reports = {"first": first}
        if first["application"] != "edited":
            generic = "The candidate failed validation. Review the requested change."
            detail = first.get("feedback") or first["error"] or generic
            if first["application"] == "invalid_edit":
                generic = detail
                history = [
                    line
                    for line in task["header"].splitlines()
                    if line.startswith(("parent_failure_example=", "parent_control_example="))
                ]
                detail = (
                    generic
                    + "\nUnedited parent replay (the draft did not run):\n"
                    + "\n".join(history)
                )
            prompts = retry_prompts(tok, prompt, raw["response"], generic, detail)
            arms = list(zip(("retry_generic", "retry_evidence"), prompts, strict=True))
            for arm, p in arms if i == 0 else reversed(arms):
                turns[arm] = _generate(p, model, cache, LIMIT)
                reports[arm] = inspect(turns[arm][1])
            # 探索组只改变回覆格式，两个条件共享同一个语句菜单和输出限额。
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, task["revision"], root)
                code = (root / MODULE).read_text("utf8")
            fn = next(
                n for n in ast.parse(code).body if isinstance(n, ast.FunctionDef) and n.name == name
            )
            shown = {int(s.partition("|")[0]) for s in task["sources"][MODULE].splitlines()}
            editor = statement_choices(MODULE, name, fn, code.splitlines(), shown)
            if not editor:
                raise DMSAError("no editable statement in visible function")
            feedback = [generic, detail]
            if preserve:
                protected = task["preserve"]
                feedback.append(
                    detail + "\nKeep this historical assertion passing:\n" + protected
                    if protected
                    else detail
                )
            prompts = retry_prompts(
                tok,
                "Request: " + prompt.partition("\nRequest: ")[2],
                raw["response"],
                *feedback,
                instruction=editor.instruction,
            )
            for arm, p in zip(statement_arms, prompts, strict=True):
                key, response = _generate(p, model, cache, LIMIT, schema=editor.schema)
                try:
                    expanded = editor.expand(response["response"])
                except CodingMemoryValidationError as exc:
                    expanded = ""
                    reports[arm] = {"application": "invalid_edit", "error": str(exc)}
                else:
                    reports[arm] = inspect({"response": expanded})
                turns[arm] = (key, {**response, "expanded": expanded})
            if len({turns[arm][1]["prompt_eval_count"] for arm in statement_arms}) != 1:
                raise DMSAError("statement retry inputs did not match")
            if (
                turns["retry_generic"][1]["prompt_eval_count"]
                != turns["retry_evidence"][1]["prompt_eval_count"]
            ):
                raise DMSAError("runtime did not see matched retry inputs")
        for arm in retries:
            if arm not in turns:
                turns[arm] = turns["first"]
                reports[arm] = reports["first"]
        answers[name] = turns
        observations[name] = reports
    return judge_answers(repo, plan, registrations, answers, observations, retries)


def run(repo, lab, output, *, preserve=False, answer_cache=None):
    """哈希锁定父版输入、旧样例、检查规则与具体模型；初评前写入计划。"""
    model = version()
    if model != MODEL_HASH:
        raise DMSAError("expected the frozen 4B solver")
    tok = codec()
    plan = {}
    registrations = {}
    for name, commit in TASKS.items():
        parent = git(repo, "rev-parse", commit + "^").decode().strip()
        query = git(repo, "show", "-s", "--format=%s", commit).decode().strip()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            checkout(repo, parent, root)
            rec, observed, baseline, quote, header = prepare(root, parent, query, name)
            if "failed" in suite(repo, parent, root, [rec.node]).values():
                raise DMSAError("cited test already failed on parent")
            _, numbered = function(root, MODULE, name)
        sources = {MODULE: numbered}
        prompt = (
            "Change only the necessary shown Python source lines. Return JSON edits using file, "
            "first, last (inclusive) and replacement with exact indentation.\nRequest: "
            + query
            + "\nSource:\n"
            + MODULE
            + "\n"
            + numbered
            + "\nHistorical test before this change:\n"
            + quote
            + "\n/no_think"
        )
        if len(tok.encode(prompt).ids) + LIMIT > 4096:
            raise DMSAError("first draft context exceeded")
        protection = next(
            (line for line in header.splitlines() if line.startswith("historical_preserve=")), ""
        )
        if preserve and name == "accumulate" and not protection:
            raise DMSAError("preservation assertion missing from Search")
        plan[name] = {
            "revision": parent,
            "task": commit,
            "query": query,
            "sources": sources,
            "prompt": prompt,
            "node": TEST + "::test_" + name,
            "quote": quote,
            "header": header,
            "recipe": rec.recipe,
            "baseline": rec.baseline,
            "observations": observed,
            "preserve": protection.partition(" ")[2],
        }
        registrations[name] = (rec, observed, baseline)
    frozen = {
        "inputs": plan,
        "model": model,
        "first_limit": LIMIT,
        "retry_limit": LIMIT,
        "accept": "no passing probe lost, cited failing probe repaired, cited old test passes",
        "retry_formats": ["ranges", "exploratory_single_statement"],
        "preserve": preserve,
    }
    key = digest(frozen)
    write(lab / "plans" / (key + ".json"), frozen)
    cases = evaluate(
        repo, answer_cache or lab / "answers", model, tok, plan, registrations, preserve=preserve
    )
    write(output, {"plan": key, "model": model, "limits": [LIMIT, LIMIT], "cases": cases})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("repo", "lab", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--preserve", action="store_true")
    parser.add_argument("--answer-cache", type=Path)
    opts = parser.parse_args()
    run(
        opts.repo.resolve(),
        opts.lab.resolve(),
        opts.output.resolve(),
        preserve=opts.preserve,
        answer_cache=opts.answer_cache,
    )
