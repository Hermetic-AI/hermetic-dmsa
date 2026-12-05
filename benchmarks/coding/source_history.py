"""在固定的 diff 字符额度内，从同一祖先的 Git 原文附上静态调用出处。"""

import re
from pathlib import Path

from benchmarks.coding.public_cases import git
from benchmarks.coding.public_history import pack_diff
from dmsa.memory import snapshot_witnesses


def source_payload(repo: Path, revision: str, raw: str, budget: int = 1800):
    """保留原有文件覆盖，在剩余额度中按固定顺序放可核验的静态记录。"""
    packed = pack_diff(raw, budget)
    paths = re.findall(r"^\+\+\+ b/([^\s]+)", packed, re.M)
    if len(paths) < 2:
        return packed, []
    files = {p: git(repo, "show", revision + ":" + p).decode("utf8", "replace") for p in paths}
    witnesses = snapshot_witnesses(revision, files)
    chosen = []
    left = budget
    for receipt in witnesses:
        trial = pack_diff(raw, left - len(receipt))
        if trial and re.findall(r"^\+\+\+ b/([^\s]+)", trial, re.M) == paths:
            chosen.append(receipt)
            left -= len(receipt)
            packed = trial
    return packed, chosen
