"""解题器的源码面: 本地模型版本、可编辑的包文件与按查询打分的源码摘录.

从 :mod:`benchmarks.coding.public_solver` 拆出（该模块超过单文件 300 行上限）。
``public_solver`` 原名再导出这里的全部公开名字, 既有的
``from benchmarks.coding.public_solver import ...`` 与 ``public_solver.<name>`` 访问不受影响。
只读检出目录, 不做任何写入。
"""

from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path
from urllib.request import urlopen

from dmsa.memory import CodingMemoryValidationError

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
