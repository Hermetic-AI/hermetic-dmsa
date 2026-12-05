"""从查询与当前源码中保守地确定唯一具名函数。"""

import ast
import re

from benchmarks.coding.function_edit import _functions


def query_scope(query: str, files: dict[str, str]) -> tuple[str, str] | None:
    """仅匹配查询完整标识符与唯一函数；歧义或不可解析时放弃。"""
    terms = set(re.findall(r"\b[A-Za-z_]\w*\b", query))
    matches = []
    for path, source in files.items():
        try:
            functions = _functions(ast.parse(source))
            for name, function in functions:
                if function.name in terms and "_" in function.name:
                    matches.append((path, name))
        except (SyntaxError, ValueError, RecursionError):
            return None
    return matches[0] if len(matches) == 1 else None
