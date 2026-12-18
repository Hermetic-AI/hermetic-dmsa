"""组装当前版本首页，核实评测快照与源码是否一致。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src/dmsa"


def _fingerprint() -> str:
    """沿用 M4 复现说明中的产品代码摘要算法。"""
    files = {path.relative_to(ROOT).as_posix(): path for path in SRC.rglob("*.py")}
    payload = "".join(
        f"{hashlib.sha256(files[name].read_bytes()).hexdigest()}  {name}\n"
        for name in sorted(files)
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _checks() -> str:
    """只展示经过摘录的汇总，内部原始记录不进入页面。"""
    data = json.loads((ROOT / "docs-evidence.json").read_text("utf8"))["m5"]
    match = _fingerprint() == data["python"]
    state = "产品 Python 源码与评测快照一致" if match else "源码摘要有变化，仅供历史对照"
    rows = [
        f"**2026-12-16 · M5 独立复验**　{state}。",
        "",
        "每组使用相同的 240 对构造题。每对的两侧和两侧之间的变化都正确，才计一次通过。",
        "",
        "| 策略 | 通过题对 | 依据齐全 | 正确答空 |",
        "| --- | --- | --- | --- |",
    ]
    for name, passed, total, complete, expected, empty, allowed in data["groups"].values():
        rows.append(f"| {name} | {passed}/{total} | {complete}/{expected} | {empty}/{allowed} |")
    rows.extend(["", "`official_score: null · 本地代理指标`"])
    return "\n".join(rows)


def _repair_checks(key: str) -> str:
    """从同题双版本的公开摘录生成整对与漏答对照。"""
    data = json.loads((ROOT / "docs-evidence.json").read_text("utf8"))[key]
    batch = {"repair": "A", "followup": "B", "final": "C", "batch_e": "E", "batch_f": "F2"}[key]
    matched = _fingerprint() == data["python"]
    state = "产品源码与修复版快照一致" if matched else "产品源码有变化，结果仅对应验收快照"
    rows = [
        f"**2026-12-16 · 独立新题 {batch}**　{state}。",
        "",
        "同一批 12 类合成题，逐组比较新旧代码。漏答只计有必需依据却返回空的搜索。",
        "",
        "| 策略 | 原版通过 | 修复版通过 | 原版漏答 | 修复版漏答 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, old, new, count, prior, now, n in data["groups"].values():
        rows.append(f"| {name} | {old}/{count} | {new}/{count} | {prior}/{n} | {now}/{n} |")
    rows.extend(["", "`official_score: null · 本地代理指标`"])
    return "\n".join(rows)


def on_page_markdown(markdown: str, page: Any, **kwargs: Any) -> str:
    """首页、研究进展共享同一份评测数据。"""
    if page.file.src_uri == "evaluation/progress.md":
        markdown = markdown.replace("<!-- repair-checks -->", _repair_checks("repair"))
        markdown = markdown.replace("<!-- followup-checks -->", _repair_checks("followup"))
        markdown = markdown.replace("<!-- final-checks -->", _repair_checks("final"))
        markdown = markdown.replace("<!-- batch-e -->", _repair_checks("batch_e"))
        markdown = markdown.replace("<!-- batch-f -->", _repair_checks("batch_f"))
        markdown = markdown.replace("<!-- current-checks -->", _checks())
    if page.file.src_uri == "index.md":
        markdown = markdown.replace("<!-- current-checks -->", _repair_checks("batch_f"))
        status = (
            "**独立复验未见改善**　五项全开通过 19 对，核心组通过 45 对。五项仍默认关闭。"
            "[查看新旧版本对照](evaluation/progress.md)"
        )
        return markdown.replace("<!-- status -->", status)
    return markdown
