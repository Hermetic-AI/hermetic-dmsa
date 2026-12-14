"""偏好规则升级时保留旧版本，避免派生指标覆盖审计证据."""

from __future__ import annotations

import re
from typing import Any


def snapshot_previous_rule(block: dict[str, Any], rule: dict[str, Any]) -> str:
    """按旧规则版本写入不覆盖的快照键，并返回该键."""
    version = str(rule.get("rule_version") or "v1")
    if version == "v1":
        key = "rule_entities_v1"
    else:
        safe_version = re.sub(r"[^a-zA-Z0-9_-]+", "_", version)
        key = f"rule_snapshot_{safe_version}"
    block.setdefault(key, rule)
    return key
