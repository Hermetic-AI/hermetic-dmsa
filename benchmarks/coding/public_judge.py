"""区分被候选改坏的测试收集与运行环境故障，并重判已经保存的编辑。"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_solver import solve, version

_EXCEPTION = re.compile(
    r"^E[ \t]+(?:Name|Import|Type|Attribute|Syntax|Value|ModuleNotFound)Error:[^\r\n]*", re.M
)
_FRAME = re.compile(r"^((?:[A-Za-z]:)?[^\r\n]*?\.py):\d+:", re.M)
_QUOTED_FRAME = re.compile(r'^\s*(?:E\s+)?File "([^"\r\n]+\.py)", line \d+', re.M)


def judge(
    repo: Path,
    case: dict,
    root: Path,
    edit_status: str,
    *,
    case_outcomes: dict[str, str] | None = None,
) -> tuple[int, str]:
    """核对旧版可执行、栈帧落在改过的文件，且同一候选独立运行两次均报相同异常。"""
    code, detail = independent_tests(
        repo,
        case["task"],
        root,
        case["nodes"],
        **({"case_outcomes": case_outcomes} if case_outcomes is not None else {}),
    )
    if code != 2 or edit_status != "edited":
        return code, detail
    expanded = not (
        _EXCEPTION.search(detail) and (_FRAME.search(detail) or _QUOTED_FRAME.search(detail))
    )
    if expanded:
        code, detail = independent_tests(repo, case["task"], root, case["nodes"], trace=True)
    exception = _EXCEPTION.search(detail)
    if code != 2 or not exception:
        return code, detail
    with tempfile.TemporaryDirectory() as tmp:
        pristine = Path(tmp)
        checkout(repo, case["revision"], pristine)
        changed_frame = False
        for frame in _FRAME.findall(detail) + _QUOTED_FRAME.findall(detail):
            name = Path(frame.replace("\\", "/"))
            if name.is_absolute():
                try:
                    name = name.resolve().relative_to(root.resolve())
                except ValueError:
                    continue
            if ".." in name.parts or name.parts[0] in ("tests", "test"):
                continue
            old, new = pristine / name, root / name
            if old.is_file() and new.is_file() and old.read_text("utf8") != new.read_text("utf8"):
                changed_frame = True
                break
        if not changed_frame:
            return code, detail
        before, _ = independent_tests(repo, case["task"], pristine, case["nodes"])
        if before != 1:
            return code, detail
    if expanded:
        again, replay = independent_tests(repo, case["task"], root, case["nodes"], trace=True)
    else:
        again, replay = independent_tests(repo, case["task"], root, case["nodes"])
    repeated = _EXCEPTION.search(replay)
    if again == 2 and repeated and repeated.group() == exception.group():
        return 1, "candidate_edit_broke_collection (raw judge code 2, repeated)\n" + detail
    return code, detail


def rejudge(lab: Path) -> None:
    """只重放此前无法判定的实验臂，验证原始提示指纹，保留判定依据。"""
    model = version()
    for file in sorted((lab / "paired-v2").glob("*/*/*/*/*.json")):
        row = json.loads(file.read_text("utf8"))
        if row.get("status") != "infra" or "evidence" not in row:
            continue
        if model != row["model"]:
            raise ValueError("different answer model")
        repo = lab / "sources" / row["repo"]
        case = {**row, "nodes": row["test_nodes"]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(repo, row["revision"], root)
            report = solve(root, row["query"], row["repo"], row["evidence"], model, lab / "cache")
            if "prompt_hash" in row and report["prompt_hash"] != row["prompt_hash"]:
                raise ValueError("changed prompt; original comparison invalid")
            code, details = judge(repo, case, root, report["edit_status"])
        row.update(
            report, test_exit=code, detail=details, status="ok" if code in (0, 1) else "infra"
        )
        temp = file.with_suffix(".rejudge-tmp")
        temp.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8")
        temp.replace(file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    rejudge(parser.parse_args().lab.resolve())
