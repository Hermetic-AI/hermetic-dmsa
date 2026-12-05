"""在父版按题面选择可运行的相关测试，不读取目标提交的测试。"""

import re
from pathlib import Path

from benchmarks.coding.public_cases import independent_tests, test_nodes

STOP = {"fix", "support", "add", "the", "for", "with", "and", "when", "from", "test"}


def choose_parent_tests(repo: Path, revision: str, root: Path, query: str) -> list[str]:
    """只从父版测试名和路径选择，逐个预检，限制尝试次数。"""
    terms = set(re.findall(r"[a-z][a-z0-9]{2,}", query.lower())) - STOP
    candidates = []
    for path in sorted(root.rglob("test_*.py")):
        relative = path.relative_to(root)
        if "tests" not in relative.parts[:-1] or path.resolve() != path.absolute():
            continue
        try:
            names = test_nodes(path.read_bytes())
        except (SyntaxError, UnicodeError, ValueError):
            continue
        for name in names:
            words = set(
                re.findall(r"[a-z][a-z0-9]{2,}", (relative.as_posix() + " " + name).lower())
            )
            score = len(terms & words)
            if score:
                candidates.append((-score, relative.as_posix() + "::" + name))
    selected = []
    for _, node in sorted(candidates)[:12]:
        status, _ = independent_tests(repo, revision, root, [node])
        if status == 0:
            selected.append(node)
        if len(selected) == 3:
            break
    return selected
