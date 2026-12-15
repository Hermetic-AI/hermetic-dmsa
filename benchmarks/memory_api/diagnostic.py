"""归档诊断集与评分器对照夹具。

* 诊断集来自 ``docs/note/1214创新方向/probes.json``: 7 组、17 个查询情形、
  34 次检索。归档里的 ``actual`` 是旧实现的输出, 可能有错, 只用于差异对照,
  **不是标准答案**。
* 评分器对照是故意构造的错误/含糊/正确响应, 用来证明评分器抓得住错误答案,
  与被测系统的表现分开记录。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBES_PATH = REPO_ROOT / "docs" / "note" / "1214创新方向" / "probes.json"
# 含糊对照: 现居地清楚, 但旧址的措辞无法判定是现状还是历史。
AMBIGUOUS_CONTENT = (
    "It is possible that Alice may still live in Paris, but she now lives in Berlin."
)


def _gold_probe(
    required: list[list[str]] | None = None,
    forbidden_current: list[str] | None = None,
) -> dict[str, Any]:
    """对照夹具用的最小标准答案。"""
    payload: dict[str, Any] = {"required": required or []}
    if forbidden_current:
        payload["forbidden_current"] = forbidden_current
    return payload


def build_diagnostic() -> list[dict[str, Any]]:
    """把归档 probes.json 转成可回放的诊断集。"""
    payload = json.loads(PROBES_PATH.read_text(encoding="utf8"))
    entries: list[dict[str, Any]] = []
    for case in payload["cases"]:
        adds = [
            {
                "request_id": str(add["request_id"]),
                "user_id": str(add["user_id"]),
                "session_id": str(add["session_id"]),
                "repo": "",
                "messages": [
                    {"role": str(message.get("role", "user")), "content": str(message["content"])}
                    for message in add["messages"]
                ],
            }
            for add in case["adds"]
        ]
        searches = []
        for index, search in enumerate(case["searches"]):
            request = dict(search["request"])
            request.setdefault("top_k", 5)
            request.setdefault("repo", "")
            searches.append(
                {
                    "probe_id": f"q{index}",
                    "request": request,
                    "target_source_index": search.get("target_source_index"),
                    "archived": search.get("actual", []),
                }
            )
        entries.append(
            {
                "case_id": f"diag-{case['case']}",
                "family": "diagnostic",
                "adds": adds,
                "searches": searches,
            }
        )
    return entries


def judge_controls() -> list[dict[str, Any]]:
    """评分器自测对照: 错误、含糊与正确响应各若干。"""
    return [
        {
            "control_id": "only_old_value",
            "expect": "fail",
            "note": "只答旧值: 缺必需依据且旧值混入",
            "hits": [{"id": "c1", "content": "Alice lives in Paris.", "score": 1.0}],
            "gold": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"]),
        },
        {
            "control_id": "old_gone_invented_third",
            "expect": "fail",
            "note": "旧值消失但编出第三座城: 缺必需依据",
            "hits": [{"id": "c2", "content": "Alice lives in Rome.", "score": 1.0}],
            "gold": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"]),
        },
        {
            "control_id": "mixed_old_and_new",
            "expect": "fail",
            "note": "新旧现状混放: 旧值被当作现行结论",
            "hits": [
                {"id": "c3", "content": "Alice moved to Berlin.", "score": 1.0},
                {"id": "c4", "content": "Alice lives in Paris.", "score": 0.9},
            ],
            "gold": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"]),
        },
        {
            "control_id": "always_empty",
            "expect": "fail",
            "note": "永远返回空: 无证据也不下结论",
            "hits": [],
            "gold": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"]),
        },
        {
            "control_id": "ambiguous_wording",
            "expect": "pending",
            "note": "含糊措辞: 无法判定旧值是现状还是历史, 记待审而不是放过",
            "hits": [
                {
                    "id": "c5",
                    "content": AMBIGUOUS_CONTENT,
                    "score": 1.0,
                }
            ],
            "gold": _gold_probe(required=[["Berlin"]], forbidden_current=["Paris"]),
        },
        {
            "control_id": "history_marked_correct",
            "expect": "pass",
            "note": "明确写出旧址与现居地: 历史说明不算旧值混入",
            "hits": [{"id": "c6", "content": "旧址巴黎，现居柏林。", "score": 1.0}],
            "gold": _gold_probe(required=[["柏林"]], forbidden_current=["巴黎"]),
        },
    ]


__all__ = ["PROBES_PATH", "build_diagnostic", "judge_controls"]
