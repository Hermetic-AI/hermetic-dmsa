"""路径边界防护：任何用户可控路径都必须先落在允许的根目录内。"""

from __future__ import annotations

from pathlib import Path

from dmsa.errors import ConsoleError


def is_within(root: Path, candidate: Path) -> bool:
    """判断 candidate 是否位于 root 之内（不做符号链接解析）。"""
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def resolve_within(root: Path, candidate: str | Path) -> Path:
    """把 candidate 解析为绝对路径，并拒绝越界与符号链接逃逸。

    解析后再判定边界，因此 ``../`` 与指向外部的符号链接都会被拒绝。
    """
    base = Path(root).expanduser().resolve()
    target = Path(candidate).expanduser()
    if not target.is_absolute():
        target = base / target
    resolved = target.resolve()
    if not is_within(base, resolved):
        raise ConsoleError("path escapes the allowed root")
    return resolved


def relative_label(root: Path, candidate: Path) -> str:
    """返回相对 root 的 POSIX 路径；越界时只回显文件名，避免泄露本机布局。"""
    base = Path(root).expanduser().resolve()
    resolved = Path(candidate).expanduser().resolve()
    if is_within(base, resolved):
        return resolved.relative_to(base).as_posix()
    return resolved.name
