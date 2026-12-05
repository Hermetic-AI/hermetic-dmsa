"""保存真实补丁，并在干净父版本上复查已通过目标测试的解答。"""

import difflib
import tempfile
from pathlib import Path

from benchmarks.coding.public_cases import checkout, git, independent_tests
from benchmarks.coding.public_solver import package_files


def audit_patch(repo, revision, root, before, passed):
    """从新检出只移植本次修改的源码，执行所有父版本 test_*.py 模块。"""
    after = package_files(root, repo.name)
    edited = {p: code for p, code in after.items() if code != before[p]}
    patch = "".join(
        line
        for path, code in edited.items()
        for line in difflib.unified_diff(
            before[path].splitlines(True), code.splitlines(True), fromfile=path, tofile=path
        )
    )
    result = {"patch": patch, "full_parent_exit": None}
    if passed:
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            checkout(repo, revision, tree)
            for path, code in edited.items():
                (tree / path).write_text(code, encoding="utf8")
            paths = (
                git(repo, "ls-tree", "-r", "--name-only", revision, "tests").decode().splitlines()
            )
            modules = sorted(
                p for p in paths if Path(p).name.startswith("test_") and p.endswith(".py")
            )
            result["full_parent_exit"], detail = independent_tests(repo, revision, tree, modules)
            result["full_parent_detail"] = detail[-800:]
    return result
