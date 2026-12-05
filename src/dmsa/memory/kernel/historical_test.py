"""从带版本的历史工具实测中找一个与当前题面有词项重合的旧测试。"""

import re
from collections.abc import Mapping
from pathlib import PurePosixPath

from dmsa.memory.kernel.selector import CHECK

HEADER = re.compile(r"\[historical-pytest rev=(?:[0-9a-f]{40}|[0-9a-f]{64})\]")
STOP = {"fix", "test", "tests", "cache", "with", "for", "the", "use", "and", "when", "py", "class"}
_OP = re.compile(r"(?:shallow:copy\.copy|deep:copy\.deepcopy)(?:@[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)?")
_COPY = re.compile(
    r"\b(?:(shallow|deep)[ -]?cop(?:y(?:ing)?|ies)|copy\.(deepcopy|copy)|__(deepcopy|copy)__)\b"
    r"|(浅拷贝|深拷贝)",
    re.I,
)


def requested_copy(query: str) -> str:
    """只识别明确的复制方式。两个方式并列或意图被否定时留给原检索。"""
    matches = list(_COPY.finditer(query))
    if not matches:
        return ""
    first = matches[0]
    if re.search(
        r"(?:\b(?:not|without|never|avoid)\s+(?:a\s+)?|不(?:要|使用)?)$",
        query[: first.start()],
        re.I,
    ):
        return ""

    def label(match: re.Match[str]) -> str:
        return (
            "deep:copy.deepcopy" if re.search(r"deep|深", match[0], re.I) else "shallow:copy.copy"
        )

    primary = label(first)
    for other in matches[1:]:
        if label(other) == primary:
            continue
        # “浅拷贝在某些条件下误做深拷贝”以被修的主操作为准。
        if not (
            re.match(r"\s+of\b", query[first.end() : other.start()], re.I)
            and other[0].lower().endswith("copying")
        ):
            return ""
    return primary


def test_terms(text: str) -> set[str]:
    """规范化 Python 用例名、类名和普通问题中的词。"""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w.rstrip("s") for w in words if len(w) > 2 and w not in STOP}


def copy_subject(query: str) -> str:
    """从复制动作紧邻的宾语中识别可核对的类名，避免把同一题中的另一个名词当对象。"""
    action = _COPY.search(query)
    if action is None:
        return ""
    match = re.match(
        r"[\s(]*(?:of\s+)?(?:the\s+|a\s+)?(timed\s+caches?|caches?|dicts?|lists?|functions?)\b",
        query[action.end() :],
        re.I,
    )
    if match:
        return "".join(match[1].lower().split()).removesuffix("s")
    return "cache" if query[action.end() :].lstrip().startswith("缓存") else ""


def matching_call(labels: list[str], wanted: str, subject: str) -> str:
    """复制方式与接收类型必须属于同一条观测。"""
    for label in labels:
        operation, _, kind = label.partition("@")
        if operation == wanted and (
            not subject or kind.split(".")[-1].lower().lstrip("_") == subject
        ):
            return label
    return ""


def historical_test(ranked: list[tuple[str, float, Mapping[str, object]]], query: str) -> str:
    """只选择有明确版本和单一通过状态的工具记录，不将其归因于任何补丁。"""
    words = test_terms(query)
    wanted = requested_copy(query)
    subject = copy_subject(query) if wanted else ""
    has_observations = False
    best: tuple[int, int, int, str] | None = None
    for pos, (cid, _, row) in enumerate(ranked[:32]):
        if row["role"] != "tool":
            continue
        lines = str(row["text"]).splitlines()
        if not 2 <= len(lines) <= 4 or not HEADER.fullmatch(lines[0]):
            continue
        labels: list[str] = []
        if lines[-1].startswith("observed_operations="):
            labels = lines.pop().removeprefix("observed_operations=").split(",")
            if labels != sorted(set(labels)) or any(not _OP.fullmatch(v) for v in labels):
                continue
        if len(lines) not in (2, 3):
            continue
        node = lines[1].removesuffix(" PASSED")
        if node == lines[1] or not CHECK.fullmatch(node):
            continue
        path = PurePosixPath(node.partition("::")[0])
        if path.is_absolute() or ".." in path.parts or "\\" in node or ":" in str(path):
            continue
        definition = ""
        if len(lines) == 3:
            match = re.fullmatch(r"definition=((?:tests?/)[\w./-]+\.py)::([\w.]+)", lines[2])
            if not match or ".." in PurePosixPath(match[1]).parts:
                continue
            if match[2].split(".")[-1] != node.partition("[")[0].split("::")[-1]:
                continue
            definition = f"historical_test_definition={match[1]}::{match[2]} @{cid}\n"
        overlap = len(words & test_terms(node))
        has_observations |= bool(labels)
        verified = matching_call(labels, wanted, subject)
        if overlap or verified:
            operation = f"historical_operation={verified} @{cid}\n" if verified else ""
            pick = (
                -int(bool(verified)),
                -overlap,
                pos,
                f"historical_test={node} PASSED @{cid}\n" + definition + operation,
            )
            if best is None or pick < best:
                best = pick
    if wanted and has_observations and (not best or best[0] == 0):
        return "historical_test=missing\nhistorical_operation=missing\n"
    return best[3] if best else ""
