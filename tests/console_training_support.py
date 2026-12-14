"""训练工作台测试共用的常量、标签请求体与评测产物夹具。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.console_rsi_support import SCOPE

VERTICAL_RUN = "vertical-smoke"
CODING_RUN = "coding-smoke"
BLANK_RUN = "no-query"


def _label_body(info: dict[str, Any], trace_id: str) -> dict[str, Any]:
    """构造一条合法的显式标签请求体。"""
    return {
        "scope": SCOPE,
        "trace_id": trace_id,
        "outcome": "failure",
        "kind": "missing_context",
        "relevant_ids": [info["relevant"]],
        "labeled_by": "annotator-7",
    }


def _write_artifacts(root: Path) -> None:
    """写入三种形状的最小评测产物：垂直问答、coding 噪声档与无查询行。"""
    results = root / "benchmarks" / "results"
    results.mkdir(parents=True, exist_ok=True)
    vertical = {
        "evaluation_type": "longmemeval_retrieval_local",
        "official_score": None,
        "metrics": {"overall": {}},
        "rows": [
            {
                "question_id": "q-0",
                "question_type": "single",
                "question": "cache returns stale data",
            },
            {
                "question_id": "q-1",
                "question_type": "multi",
                "question": "retry loop never backs off",
            },
        ],
    }
    coding = {
        "evaluation_type": "coding_local",
        "official_score": None,
        "metrics": {"evidence_recall": 0.5},
        "noise_levels": {
            "low": [
                {
                    "task_id": "bug-cache-001",
                    "kind": "bug",
                    "arm": "sparse",
                    "query": "cache stale revision",
                },
                {
                    "task_id": "bug-retry-002",
                    "kind": "bug",
                    "arm": "sparse",
                    "case": {"repo": "flask", "query": "retry backoff"},
                },
            ]
        },
    }
    blank = {
        "evaluation_type": "coding_local",
        "official_score": None,
        "metrics": {},
        "rows": [
            {"task_id": "no-query-001", "kind": "bug", "arm": "sparse"},
            {"kind": "bug", "arm": "sparse"},
        ],
    }
    for name, payload in (
        (VERTICAL_RUN, vertical),
        (CODING_RUN, coding),
        (BLANK_RUN, blank),
    ):
        (results / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")


def _import(client: Any, run_id: str, **extra: Any) -> Any:
    """POST 一次评测行导入。"""
    return client.post(
        "/api/training/import-eval-case", json={"run_id": run_id, "scope": SCOPE, **extra}
    )
