"""Deterministic local edit solver. Only tracked source excerpts enter its edit surface.

源码面（模型版本、包文件、摘录）拆在 :mod:`benchmarks.coding.solver_surface`; 这里原名
再导出, 既有的 ``from public_solver import ...`` 与 ``public_solver.<name>`` 访问不受影响。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.budget_contract import (
    REPAIR_TOTAL_OUTPUT,
    SINGLE_SHOT_FIRST_LIMIT,
    BudgetContractError,
    retry_budget,
    validate_first_limit,
)
from benchmarks.coding.edit_application import apply_edits as _apply
from benchmarks.coding.edit_application import json_complete
from benchmarks.coding.evidence_packaging import apply_mode
from benchmarks.coding.function_edit import editable_function
from benchmarks.coding.generation_cache import generate
from benchmarks.coding.public_cases import parent_test
from benchmarks.coding.search_replace import SearchReplace
from benchmarks.coding.solver_surface import MODEL, URL, excerpts, package_files
from benchmarks.coding.solver_surface import STOP as STOP
from benchmarks.coding.solver_surface import version as version
from benchmarks.coding.statement_edits import SCHEMA, StatementEdits
from dmsa.memory import CodingMemoryValidationError, SourceRead
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


_DEFAULT_SCHEMA: Any = object()


def _generate(
    prompt: str, model_hash: str, cache: Path, limit: int, *, schema: Any = _DEFAULT_SCHEMA
) -> tuple[str, dict[str, Any]]:
    """生成一次并按请求体指纹缓存；显式 schema=None 走自由文本协议，其余用给定约束。"""
    return generate(
        prompt,
        model_hash,
        cache,
        limit,
        model=MODEL,
        url=URL,
        schema=SCHEMA if schema is _DEFAULT_SCHEMA else schema,
    )


def _complete(editor: Any, answer: str) -> bool:
    """按所用编辑协议判断回答是否写完。"""
    if isinstance(editor, SearchReplace):
        return editor.complete(answer)
    return json_complete(answer)


def solve(
    root: Path,
    query: str,
    package: str,
    evidence: str,
    model_hash: str,
    cache: Path,
    *,
    extra: SourceRead | None = None,
    second: SourceRead | None = None,
    repair: bool = False,
    first_limit: int | None = None,
    read_window: Callable[[str], str] | None = None,
    scoped: bool = False,
    statement_edits: bool = False,
    search_replace: bool = False,
    behavior: BehaviorCheck | None = None,
    evidence_mode: str = "keep",
) -> dict[str, Any]:
    """Cache by full prompt and model digest, and apply exact unique replacements atomically."""
    if evidence_mode not in {"keep", "augment", "prune"}:
        raise CodingMemoryValidationError("unsupported evidence mode")
    initial_limit = first_limit if first_limit is not None else (256 if repair else 512)
    # 白名单来自 budget_contract 的共享契约: 臂注册与解题器引用同一份档位,
    # 错配在预检阶段暴露, 不会消耗生成预算后才报错.
    try:
        validate_first_limit(initial_limit)
    except BudgetContractError as exc:
        raise CodingMemoryValidationError(str(exc)) from exc
    if not repair and initial_limit != SINGLE_SHOT_FIRST_LIMIT:
        raise CodingMemoryValidationError("unsupported initial output allocation")
    sources = excerpts(root, query, package)
    sources, evidence = apply_mode(evidence_mode, sources, evidence, package_files(root, package))
    source_text = json.dumps(sources, ensure_ascii=False)
    supplement = ""
    if read_window is not None:
        supplement = "\nAdditional current source (numbered):\n" + read_window(
            "\n".join(item.text for item in (extra, second) if item is not None)
        )
    instructions = (
        "Make the requested Python change. Return only minimal changed lines, by inclusive "
        "line numbers. "
        "Keep indentation in replacement, omit line numbers from it. Edit only shown lines. "
        "If no edit is justified return an empty list.\n"
    )
    context = (
        query
        + "\nSource files:\n"
        + source_text
        + supplement
        + "\nPrior memory (quoted observations):\n"
        + evidence
    )
    for item in (extra, second):
        if item is None:
            continue
        if read_window is None:
            raise CodingMemoryValidationError("an extra read requires its prompt window")
        body = package_files(root, package).get(item.path)
        read_only = body is None
        if read_only:
            body = parent_test(root, item.path)
        if (
            not item.lines
            or item.first < 1
            or body is None
            or tuple(body.splitlines()[item.first - 1 : item.first - 1 + len(item.lines)])
            != item.lines
        ):
            raise CodingMemoryValidationError(
                "additional source does not match the current allowed checkout"
            )
        if not read_only:
            sources[item.path] = sources.get(item.path, "") + "\n" + item.numbered
    contract = None
    if scoped:
        files = package_files(root, package)
        contract = editable_function(second, files) or editable_function(extra, files)
    menu = StatementEdits(package_files(root, package), sources) if statement_edits else None
    if search_replace:
        if menu:
            raise CodingMemoryValidationError("choose one edit format")
        menu = SearchReplace(package_files(root, package), sources)
    if menu and contract:
        raise CodingMemoryValidationError("choose one edit format")
    if contract:
        prompt = (
            "Prior memory (quoted observations):\n"
            + evidence
            + "\nSource files:\n"
            + source_text
            + supplement
            + "\nRequested change: "
            + query
            + contract.instruction
        )
    else:
        prompt = (menu.instruction if menu else instructions) + context + "\n/no_think"
    editor = contract or menu

    def generate(text: str, limit: int) -> tuple[str, dict[str, Any]]:
        if editor:
            return _generate(text, model_hash, cache, limit, schema=editor.schema)
        return _generate(text, model_hash, cache, limit)

    def apply(response: str) -> tuple[str, str]:
        if editor:
            try:
                response = editor.expand(response)
            except CodingMemoryValidationError as exc:
                return "invalid_edit", str(exc)
        return (
            behavior.apply(root, sources, response) if behavior else _apply(root, sources, response)
        )

    first_key, initial = generate(prompt, initial_limit)
    status, error = apply(initial["response"])
    first_status = status
    last_reply = initial
    attempts = [first_key]
    inputs, outputs = initial["prompt_eval_count"], initial["eval_count"]
    if (
        repair
        and initial_limit < REPAIR_TOTAL_OUTPUT
        and status in {"invalid_edit", "behavior_mismatch"}
        and retry_budget(initial_limit, outputs) > 0
    ):
        feedback = (
            (
                "\nYour patch failed the historical replay. "
                if status == "behavior_mismatch"
                else "\nYour previous response did not apply. "
            )
            + error
            + ". Previous response:\n"
            + initial["response"]
            + (
                "\nReturn a corrected line and replacement."
                if contract
                else (
                    "\nReturn a complete corrected edits object "
                    "for the original numbered source."
                    if not isinstance(editor, SearchReplace)
                    else "\nReturn corrected SEARCH/REPLACE blocks for the original source."
                )
            )
            + "\n/no_think"
        )
        retry_limit = REPAIR_TOTAL_OUTPUT - (initial_limit if first_limit is not None else outputs)
        key, retry = generate(prompt + feedback, retry_limit)
        last_reply = retry
        attempts.append(key)
        inputs += retry["prompt_eval_count"]
        outputs += retry["eval_count"]
        status, final_error = apply(retry["response"])
    else:
        final_error = error

    return {
        **({"behavior_checks": behavior.attempts} if behavior else {}),
        **(
            {
                "editable_function": contract.symbol if contract else None,
                "editable_file": contract.path if contract else None,
                "editable_statements": sorted(contract.spans) if contract else [],
            }
            if scoped
            else {}
        ),
        "first_limit": initial_limit,
        "first_complete": _complete(editor, initial["response"]),
        "final_complete": _complete(editor, last_reply["response"]),
        "prompt_hash": attempts[-1],
        "prompt_hashes": attempts,
        "input_tokens": inputs,
        "output_tokens": outputs,
        "initial_status": first_status,
        "initial_error": error,
        "final_error": final_error,
        "edit_status": status,
    }
