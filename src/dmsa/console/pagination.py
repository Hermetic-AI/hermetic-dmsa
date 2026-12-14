"""统一分页解析与切片，避免每个接口各写一套边界处理。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from dmsa.errors import ConsoleError

DEFAULT_PAGE_SIZE = 40
MAX_PAGE_SIZE = 200

T = TypeVar("T")


@dataclass(frozen=True)
class PageParams:
    """已校验的分页参数。"""

    page: int
    page_size: int

    @property
    def offset(self) -> int:
        """返回当前页的起始下标。"""
        return (self.page - 1) * self.page_size


def parse_page(
    page: int | str | None,
    page_size: int | str | None,
    *,
    default_size: int = DEFAULT_PAGE_SIZE,
    max_size: int = MAX_PAGE_SIZE,
) -> PageParams:
    """解析并校验分页参数；非法值一律报错而不是静默回退。"""
    try:
        parsed_page = int(page) if page not in (None, "") else 1
        parsed_size = int(page_size) if page_size not in (None, "") else default_size
    except (TypeError, ValueError) as exc:
        raise ConsoleError("page and page_size must be integers") from exc
    if parsed_page < 1:
        raise ConsoleError("page must be >= 1")
    if not 1 <= parsed_size <= max_size:
        raise ConsoleError(f"page_size must be between 1 and {max_size}")
    return PageParams(parsed_page, parsed_size)


def paginate(items: Sequence[T], params: PageParams) -> dict[str, Any]:
    """对已排序序列做切片并返回统一分页信封。"""
    total = len(items)
    pages = max(1, (total + params.page_size - 1) // params.page_size)
    start = params.offset
    return {
        "items": list(items[start : start + params.page_size]),
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "pages": pages,
    }
