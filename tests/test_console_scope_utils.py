"""作用域键拆分工具的测试。"""

from __future__ import annotations

import pytest

from dmsa.console.services.scope_utils import is_composite, split_scope_key
from dmsa.errors import ConsoleError


def test_split_plain_scope_keeps_repo_argument() -> None:
    """普通作用域原样返回，仓库取调用方给出的值。"""
    assert split_scope_key("repo-a") == ("repo-a", "")
    assert split_scope_key("repo-a", "sub") == ("repo-a", "sub")
    assert is_composite("repo-a") is False


def test_split_composite_scope_recovers_both_dimensions() -> None:
    """复合分区键拆回用户与仓库；显式仓库优先。"""
    assert split_scope_key("hermetic-dmsa#hermetic-dmsa") == (
        "hermetic-dmsa",
        "hermetic-dmsa",
    )
    assert split_scope_key("hermetic-dmsa#hermetic-dmsa", "override") == (
        "hermetic-dmsa",
        "override",
    )
    assert is_composite("hermetic-dmsa#hermetic-dmsa") is True


def test_split_rejects_empty_and_leading_separator() -> None:
    """空键与以分隔符开头的键一律报错，不做静默回退。"""
    for bad in ("", "   ", "#repo"):
        with pytest.raises(ConsoleError):
            split_scope_key(bad)
    with pytest.raises(ConsoleError):
        split_scope_key(None)  # type: ignore[arg-type]


def test_split_handles_trailing_separator_as_empty_repo() -> None:
    """结尾带分隔符时仓库为空字符串，不报错。"""
    assert split_scope_key("repo-a#") == ("repo-a", "")
