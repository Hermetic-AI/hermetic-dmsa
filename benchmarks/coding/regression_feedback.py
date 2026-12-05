"""从单节点 pytest 短回溯提取可核对的旧断言和实际异常。"""

import ast
import re


def regression_feedback(node: str, source: str, trace: str) -> dict[str, str | int] | None:
    """仅引用旧源码与回溯逐字一致的一条断言；归属不清时返回空。"""
    path, _, test = node.partition("::")
    if not path.endswith(".py") or not test or "[" in test:
        return None
    normalized = "\n".join(trace.splitlines())
    failures = re.findall(r"^FAILED (\S+)", normalized, re.M)
    if [entry.replace("\\", "/") for entry in failures] != [node]:
        return None
    path_pattern = r"[/\\]".join(re.escape(part) for part in path.split("/"))
    frames = re.findall(
        rf"^{path_pattern}:(\d+): in {re.escape(test.rsplit('::', 1)[-1])}\n[ \t]+([^\n]+)",
        normalized,
        re.M,
    )
    errors = re.findall(
        r"^E[ \t]+([\w.]+(?:Error|Exception): [^\r\n]{1,180})\s*$", normalized, re.M
    )
    if len(frames) != 1 or len(errors) != 1:
        return None
    number, quote = frames[0]
    lines = source.splitlines()
    if not 0 < int(number) <= len(lines) or lines[int(number) - 1].strip() != quote.strip():
        return None
    try:
        statements = ast.parse(quote.strip()).body
    except (SyntaxError, ValueError, RecursionError):
        return None
    if len(statements) != 1 or not isinstance(statements[0], ast.Assert) or len(quote) > 180:
        return None
    return {"node": node, "line": int(number), "assertion": quote.strip(), "observed": errors[0]}
