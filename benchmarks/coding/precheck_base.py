"""评测自检的共用底座: 状态取值与单项结论的构造、JSON 读取.

单独成模块: 登记表用途检查（:mod:`benchmarks.coding.registry_check`）与其余检查
（:mod:`benchmarks.coding.precheck_checks`）都要用这份构造器, 放在任一方都会形成
循环导入。``precheck_checks`` 原名再导出这里的名字, 既有访问不受影响。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

STATUSES = ("pass", "fail", "unknown", "not_applicable")

MISSING_INPUT = "not_applicable"


def _check(name: str, status: str, *, stop: bool, detail: str, evidence: str) -> dict[str, Any]:
    """构造一条体检结论; status 不在约定取值内直接拒绝."""
    if status not in STATUSES:
        raise ValueError(f"unknown precheck status: {status}")
    return {
        "name": name,
        "status": status,
        "stop_class": stop,
        "detail": detail,
        "evidence": evidence,
    }


def _read_json(path: Path | None) -> dict[str, Any] | None:
    """读 JSON 输入; 未提供或缺文件都返回 None（调用方记 not_applicable）."""
    if path is None or not path.exists():
        return None
    return json.loads(path.read_text("utf8"))
