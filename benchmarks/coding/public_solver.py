"""Deterministic local edit solver. Only tracked source excerpts enter its edit surface."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.edit_application import apply_edits as _apply
from benchmarks.coding.edit_application import json_complete
from benchmarks.coding.function_edit import editable_function
from benchmarks.coding.public_cases import parent_test
from benchmarks.coding.statement_edits import SCHEMA, StatementEdits
from dmsa.memory import CodingMemoryValidationError, SourceRead

MODEL = os.environ.get("DMSA_BENCH_MODEL", "qwen3:30b")
URL = "http://127.0.0.1:11434/api/"
STOP = {
    "fix",
    "add",
    "support",
    "for",
    "the",
    "with",
    "and",
    "when",
    "output",
    "above",
    "from",
    "allow",
}


def version() -> str:
    """Read the content digest of the selected local Ollama model."""
    with urlopen(URL + "tags", timeout=15) as response:
        return next(m["digest"] for m in json.load(response)["models"] if m["name"] == MODEL)


def package_files(root: Path, package: str) -> dict[str, str]:
    """只读取当前包允许编辑的 Python 文件，符号链接不能指向检出目录外。"""
    root = root.resolve()
    folder = root / "src" if (root / "src").is_dir() else root / package.replace("-", "_")
    if not folder.resolve().is_relative_to(root.resolve()):
        raise CodingMemoryValidationError("source directory is outside the checkout")
    return {
        path.relative_to(root).as_posix(): path.read_text("utf8")
        for path in sorted(folder.rglob("*.py"))
        if path.is_file()
        and path.resolve() == path.absolute()
        and "tests" not in path.relative_to(folder).parts[:-1]
    }


def excerpts(root: Path, query: str, package: str) -> dict[str, str]:
    """Localize using the query alone so every arm gets the same source and edit permissions."""
    terms = {t.lower() for t in re.findall(r"[a-zA-Z_]\w{2,}", query)} - STOP
    choices: list[tuple[float, str, int, str]] = []
    for name_path, code in package_files(root, package).items():
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        lines = code.splitlines(keepends=True)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.ClassDef, ast.FunctionDef)):
                continue
            snippet = "".join(lines[node.lineno - 1 : node.end_lineno])
            if len(snippet) > 4500:
                continue
            name = node.name.lower()
            score = sum(
                8 * (t == name) + 4 * (t in name) + min(snippet.lower().count(t), 3) for t in terms
            )
            choices.append((score, name_path, node.lineno, snippet))
    picked: dict[str, str] = {}
    left = 5500
    for _, name, first, snippet in sorted(choices, key=lambda x: (-x[0], x[1], x[2])):
        if len(snippet) > left or snippet in picked.get(name, ""):
            continue
        picked[name] = (
            picked.get(name, "")
            + "\n"
            + "\n".join(f"{n}|{line}" for n, line in enumerate(snippet.splitlines(), first))
            + "\n"
        )
        left -= len(snippet)
        if left < 200:
            break
    return picked


def _generate(
    prompt: str, model_hash: str, cache: Path, limit: int, *, schema: dict[str, Any] | None = None
) -> tuple[str, dict[str, Any]]:
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "format": SCHEMA if schema is None else schema,
        "options": {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": limit},
    }
    body = json.dumps(payload, ensure_ascii=False).encode()
    key = hashlib.sha256(model_hash.encode() + body).hexdigest()
    cache.mkdir(exist_ok=True, parents=True)
    saved = cache / (key + ".json")
    if not saved.exists():
        req = Request(URL + "generate", data=body, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=360) as response:
            output = json.load(response)
        with tempfile.NamedTemporaryFile("w", dir=cache, delete=False, encoding="utf8") as stream:
            json.dump(output, stream)
        Path(stream.name).replace(saved)
    return key, json.loads(saved.read_text("utf8"))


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
    behavior: BehaviorCheck | None = None,
) -> dict[str, Any]:
    """Cache by full prompt and model digest, and apply exact unique replacements atomically."""
    initial_limit = first_limit if first_limit is not None else (256 if repair else 512)
    if initial_limit not in (256, 384, 512, 768) or (not repair and initial_limit != 512):
        raise CodingMemoryValidationError("unsupported initial output allocation")
    sources = excerpts(root, query, package)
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
        and initial_limit < 512
        and status in {"invalid_edit", "behavior_mismatch"}
        and 512 - outputs > 0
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
                else "\nReturn a complete corrected edits object for the original numbered source."
            )
            + "\n/no_think"
        )
        retry_limit = 512 - (initial_limit if first_limit is not None else outputs)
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
        "first_complete": json_complete(initial["response"]),
        "final_complete": json_complete(last_reply["response"]),
        "prompt_hash": attempts[-1],
        "prompt_hashes": attempts,
        "input_tokens": inputs,
        "output_tokens": outputs,
        "initial_status": first_status,
        "initial_error": error,
        "final_error": final_error,
        "edit_status": status,
    }
