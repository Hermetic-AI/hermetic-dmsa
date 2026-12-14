"""时序单位口径（Unix 秒）在写入/检索边界的守卫测试.

方案第 15 项要求统一毫秒与秒口径: ``SourceMessage.timestamp`` 与 ``AsOf.timestamp``
落库即按 Unix 秒解释（``storage_write.py`` 直接写进 ``created_at``），因此边界必须
拒绝毫秒量级的误传，否则时间戳会被写成公元 5 万年并让 as-of 过滤失效.
"""

from __future__ import annotations

import pytest

from dmsa.memory.coding.models import (
    MAX_UNIX_SECONDS,
    CodingMemoryValidationError,
    SourceMessage,
)
from dmsa.memory.coding.temporal import AsOf


def test_unix_seconds_accepted() -> None:
    """正常路径: 秒量级时间戳原样通过, 不做任何改写."""
    message = SourceMessage("user", "body", timestamp=1_700_000_000)
    assert message.timestamp == 1_700_000_000
    assert AsOf(timestamp=1_700_000_000).timestamp == 1_700_000_000


def test_millisecond_timestamp_rejected() -> None:
    """异常路径: 毫秒量级（JS Date.now 形态）被识别为单位错误而不是被接受."""
    with pytest.raises(CodingMemoryValidationError, match="milliseconds"):
        SourceMessage("user", "body", timestamp=1_700_000_000_000)
    with pytest.raises(CodingMemoryValidationError, match="milliseconds"):
        AsOf(timestamp=1_700_000_000_000)


def test_boundary_zero_and_max() -> None:
    """边界条件: 0 与上限前一值通过, 到达上限或负数被拒."""
    assert SourceMessage("user", "body", timestamp=0).timestamp == 0
    assert SourceMessage("user", "body", timestamp=MAX_UNIX_SECONDS - 1).timestamp == (
        MAX_UNIX_SECONDS - 1
    )
    with pytest.raises(CodingMemoryValidationError, match="Unix seconds"):
        SourceMessage("user", "body", timestamp=MAX_UNIX_SECONDS)
    with pytest.raises(CodingMemoryValidationError, match="Unix seconds"):
        SourceMessage("user", "body", timestamp=-1)
    with pytest.raises(CodingMemoryValidationError, match="Unix seconds"):
        AsOf(timestamp=MAX_UNIX_SECONDS)
