"""为生成器里的简单条件赋值生成保留原比较的耗尽处理候选。"""

import ast


def exhaustion_replacement(source: str) -> str | None:
    """在已定位的条件赋值中只处理 next 的 StopIteration，其余分支沿用旧语义。"""
    try:
        body = ast.parse(source.strip()).body
    except (SyntaxError, ValueError, RecursionError):
        return None
    if len(body) != 1 or not isinstance(body[0], ast.Assign):
        return None
    assignment = body[0]
    if len(assignment.targets) != 1 or not isinstance(assignment.targets[0], ast.Name):
        return None
    choice = assignment.value
    if not isinstance(choice, ast.IfExp) or not isinstance(choice.test, ast.Compare):
        return None
    test = choice.test
    advance = choice.body
    if not (
        isinstance(test.left, ast.Name)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and isinstance(test.comparators[0], ast.Name)
        and isinstance(advance, ast.Call)
        and isinstance(advance.func, ast.Name)
        and advance.func.id == "next"
        and not advance.keywords
        and len(advance.args) == 1
        and isinstance(advance.args[0], ast.Name)
        and isinstance(choice.orelse, ast.Name)
    ):
        return None
    name = assignment.targets[0].id
    return (
        f"if {ast.unparse(test)}:\n"
        f"    try:\n        {name} = {ast.unparse(advance)}\n"
        "    except StopIteration:\n        return\n"
        f"else:\n    {name} = {ast.unparse(choice.orelse)}"
    )
