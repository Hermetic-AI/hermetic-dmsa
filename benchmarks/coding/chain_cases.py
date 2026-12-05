"""两批公开题与仅含父提交祖先的冻结历史。"""

import json

from benchmarks.coding.public_history import history
from benchmarks.coding.public_history_checks import enrich
from benchmarks.coding.source_read_trials import write

DEVELOPMENT = {"click": {"bug": ["c53d373"], "feature": ["90a2973"]}}
PILOT = {
    **DEVELOPMENT,
    "boltons": {"bug": ["a1ea103", "efff866"], "feature": ["673e010"]},
    "humanize": {"bug": ["ca892b3", "984526c"], "feature": ["ffdf407", "d7f5dc5", "77112a4"]},
}
CONFIRMATION = {
    **DEVELOPMENT,
    "marshmallow": {"bug": ["5761bea"], "feature": ["256f0aa", "2fc8207"]},
    "tenacity": {"bug": ["0bdf1d9"], "feature": ["815c34f", "bfa2c80"]},
}


def frozen_history(lab, repo, case):
    """从父提交祖先获取历史测试，分别保存相关记录与干扰记录。"""
    cache = lab / "history" / f"{repo.name}-{case['task'][:7]}.json"
    if not cache.exists():
        good, noise = history(repo, case["revision"], case["query"])
        write(
            cache,
            [
                [enrich(repo, t, lab / "historical-checks" / repo.name) for t in group]
                for group in (good, noise)
            ],
        )
    return json.loads(cache.read_text("utf8"))
