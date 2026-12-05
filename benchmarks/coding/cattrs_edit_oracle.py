"""验证已观察任务的真实修复能否用当前语句编辑器表达。"""

import ast
import json
import tempfile
from pathlib import Path

from benchmarks.coding.edit_application import apply_edits
from benchmarks.coding.public_cases import checkout, git, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_solver import excerpts, package_files
from benchmarks.coding.source_read_trials import write
from benchmarks.coding.statement_edits import StatementEdits
from dmsa.errors import DMSAError


def run(lab: Path, output: Path) -> None:
    """用真实上游语句作为事后上限，不将它暴露给解题模型。"""
    plan = json.loads(Path("benchmarks/results/cattrs-statements.plan.json").read_bytes())
    item = next(i for i in plan["inputs"] if i["case"]["task"].startswith("304e3700"))
    case = item["case"]
    repo = lab / "sources" / case["repo"]
    path, symbol = "src/cattrs/cols.py", "namedtuple_dict_structure_factory"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td).resolve()
        checkout(repo, case["revision"], root)
        sources = excerpts(root, case["query"], case["repo"])
        files = package_files(root, case["repo"])
        menu = StatementEdits(files, sources)
        fixed = git(repo, "show", case["task"] + ":" + path).decode("utf8")
        function = next(
            n for n in ast.parse(fixed).body if isinstance(n, ast.FunctionDef) and n.name == symbol
        )
        returns = [n for n in ast.walk(function) if isinstance(n, ast.Return)]
        if len(returns) != 1 or returns[0].end_lineno is None:
            raise DMSAError("ambiguous upstream statement")
        statement = returns[0]
        location = f"{path}:{statement.lineno}"
        if location not in menu.choices:
            raise DMSAError("gold statement not editable")
        old_end, _ = menu.choices[location][0].spans[statement.lineno]
        if old_end != statement.end_lineno:
            raise DMSAError("gold statement span changed")
        replacement = "\n".join(fixed.splitlines()[statement.lineno - 1 : statement.end_lineno])
        patch = json.dumps({"edits": [{"at": location, "replacement": replacement}]})
        baseline, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
        status, error = apply_edits(root, sources, menu.expand(patch))
        actual = (root / path).read_text("utf8")
        if status != "edited" or actual != fixed or baseline != 0:
            raise DMSAError("oracle patch does not reproduce upstream file: " + error)
        old_exit, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
        target_exit, detail = judge(repo, case, root, status)
        if old_exit not in (0, 1) or target_exit not in (0, 1):
            raise DMSAError("judge unavailable: " + detail[-300:])
    write(
        output,
        {
            "task": case["task"],
            "case": case,
            "location": location,
            "source": "upstream fix, post-hoc oracle; not sent to model",
            "old_baseline": baseline,
            "status": status,
            "old_exit": old_exit,
            "target_exit": target_exit,
            "exact_upstream_file": actual == fixed,
        },
    )


if __name__ == "__main__":
    run(
        Path("../.experiments/goal-independent").resolve(),
        Path("benchmarks/results/cattrs-edit-oracle.json").resolve(),
    )
