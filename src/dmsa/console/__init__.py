"""运维控制台（L4 旁路层）。

允许 import L1–L4 的公共 API；禁止 import ``benchmarks.*``（非安装包），
评测只能通过白名单子进程模板发起。
"""

from __future__ import annotations

from dmsa.console.app import create_app
from dmsa.console.settings import ConsoleSettings

__all__ = ["ConsoleSettings", "create_app"]
