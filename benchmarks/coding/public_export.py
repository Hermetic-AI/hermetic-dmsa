"""将正式配对、上游测试清单与独立诊断整理成可随仓库交付的结果。"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from benchmarks.coding.public_cases import COMMITS


def portable(lab: Path, summary: dict, output: Path) -> None:
    """保留原始比较和分母，附上独立诊断与固定版本，省略本机路径和长测试日志。"""
    data = dict(summary)
    audits = {}
    for name in (
        "source-visibility",
        "dev-audit",
        "holdout-audit",
        "shadow-bugs",
        "human-pointer-click",
        "human-pointer-babel",
    ):
        file = lab / (name + ".json")
        if file.exists():
            values = json.loads(file.read_text("utf8"))
            audits[name] = [{k: v for k, v in row.items() if k != "detail"} for row in values]
    data["audits"] = audits
    data["snapshots"] = {
        name: json.loads((lab / (name + ".json")).read_text("utf8"))["source_sha256"]
        for name in ("baseline", "candidate-source", "final-reader")
        if (lab / (name + ".json")).exists()
    }
    for name, key in (
        ("candidate", "frozen_candidate"),
        ("multi-patch", "reported_write_regression"),
    ):
        file = lab / (name + ".json")
        if file.exists():
            data[key] = json.loads(file.read_text("utf8"))
    data["upstream_tasks"] = []
    for repo, groups in COMMITS.items():
        for ref in " ".join(groups).split():
            file = lab / "cases" / (repo + "-" + ref + ".json")
            if file.exists():
                task = json.loads(file.read_text("utf8"))
                data["upstream_tasks"].append(
                    {
                        k: task.get(k)
                        for k in (
                            "repo",
                            "task",
                            "revision",
                            "query",
                            "kind",
                            "split",
                            "status",
                            "base",
                            "gold",
                            "nodes",
                        )
                    }
                )
    chosen = [
        r for r in data["cases"] if r["split"] == "holdout" and r["arm"] == data.get("chosen")
    ]
    data["holdout_controls"] = {
        arm: dict(Counter(r["controls"].get(arm, "unjudged") for r in chosen))
        for arm in ("none", "control", "new-old", "old-new")
    }
    tmp = output.with_suffix(output.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf8")
    tmp.replace(output)
