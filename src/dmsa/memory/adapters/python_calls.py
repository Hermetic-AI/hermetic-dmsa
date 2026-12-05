"""从可解析 Python 代码和栈帧提取带模块名的调用边。"""

import ast
import re

FENCED = re.compile(r"\x60{3}(?:python|py)?[ \t]+path=([^\s\x60]+\.py)\r?\n(.*?)\x60{3}", re.S)
FRAME = re.compile(r'File "([^"]+\.py)", line \d+, in ([A-Za-z_]\w*)')


def bindings(text: str) -> set[tuple[str, str]]:
    """只连接文件内函数和显式导入的函数；动态对象的方法保持未知。"""
    edges = {("frame_at", f"{p.replace(chr(92), '/')}::{f}") for p, f in FRAME.findall(text)}
    for path, code in FENCED.findall(text):
        try:
            module = ast.parse(code)
        except (ValueError, SyntaxError, RecursionError):
            continue
        defs = {
            f.name: f"{path}::{f.name}"
            for f in module.body
            if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        edges.update(("defines_at", key) for key in defs.values())
        imports = dict(defs)
        for node in module.body:
            if isinstance(node, ast.ImportFrom) and node.module:
                parent = path.split("/")[:-1]
                if node.level > len(parent) + 1:
                    continue
                folder = parent[: len(parent) - node.level + 1] if node.level else []
                target = "/".join([*folder, *node.module.split(".")]) + ".py"
                for alias in node.names:
                    imports[alias.asname or alias.name] = f"{target}::{alias.name}"
        for call in ast.walk(module):
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id in imports
            ):
                edges.add(("calls_at", imports[call.func.id]))
    return edges
