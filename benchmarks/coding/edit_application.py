"""对普通和函数内补丁统一校验展示行、重叠区间与 Python 语法。"""

import json
import re
from pathlib import Path


def json_complete(answer: str) -> bool:
    """判断模型是否写完一份可解析的 JSON。"""
    try:
        json.loads(answer)
    except (ValueError, TypeError):
        return False
    return True


def apply_edits(root: Path, sources: dict[str, str], answer: str) -> tuple[str, str]:
    """所有文件核验通过后，将模型提供的行替换写入当前检出。"""
    changes: dict[Path, list[tuple[int, int, str]]] = {}
    status = "edited"
    try:
        edits = json.loads(answer)["edits"]
        if not isinstance(edits, list):
            return "invalid_edit", "edits must be an array"
        if not edits:
            status = "abstained"
        for edit in edits:
            name, first, last, new = (edit[k] for k in ("file", "first", "last", "replacement"))
            if (
                name not in sources
                or type(first) is not int
                or type(last) is not int
                or first < 1
                or last - first > 4500
                or first > last
            ):
                return "invalid_edit", "unknown file or invalid inclusive range"
            shown = {int(n) for n in re.findall(r"^(\d+)\|", sources[name], re.M)}
            if not set(range(first, last + 1)) <= shown or not isinstance(new, str):
                return (
                    "invalid_edit",
                    f"range outside shown lines or invalid replacement in {name}: {first}-{last}",
                )
            patches = changes.setdefault(root / name, [])
            if any(first <= hi and last >= lo for lo, hi, _ in patches):
                return "invalid_edit", f"overlapping edits in {name}"
            patches.append((first, last, new))
        prepared = {}
        for path, patches in changes.items():
            lines = path.read_text("utf8").splitlines(keepends=True)
            for first, last, new in sorted(patches, reverse=True):
                lines[first - 1 : last] = [new.rstrip("\n") + "\n"] if new else []
            prepared[path] = "".join(lines)
            compile(prepared[path], str(path), "exec", dont_inherit=True)
        for path, content in prepared.items():
            path.write_text(content, encoding="utf8")
    except SyntaxError as exc:
        return (
            "invalid_edit",
            f"Python syntax: {exc.msg} at line {exc.lineno} in {path.relative_to(root).as_posix()}",
        )
    except (TypeError, KeyError, ValueError):
        return "invalid_edit", "incomplete JSON or malformed edit"
    return status, ""
