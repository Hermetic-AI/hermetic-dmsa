"""离线重算既有结果中偏好题的完整答案 embedding 相似度.

只修改派生偏好指标并保留原 JSON 的其余内容；不重新生成答案、不改变主指标。
默认写新文件，避免覆盖原始结果；旧首行相似度保留在
``embedding_similarity_first_line``。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.embedders import make_embedder
from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.scoring import (
    RULE_SCORE_VERSION,
    refresh_preference_embeddings,
    refresh_preference_rules,
)
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.refresh_embeddings_cli")


def rows_from_payload(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """兼容 QA 报告与 replay_compare 的 runs 结构；返回行列表与位置."""
    if isinstance(payload.get("rows"), list):
        return payload["rows"], "rows"
    runs = payload.get("runs")
    if isinstance(runs, list):
        rows: list[dict[str, Any]] = []
        for run in runs:
            if isinstance(run, dict) and isinstance(run.get("rows"), list):
                rows.extend(run["rows"])
        return rows, "runs"
    raise VerticalEvalError("result must contain rows or runs[].rows")


def recompute_metrics(payload: dict[str, Any]) -> int:
    """从 rows 重算顶层或每个 run 的 metrics；返回更新的指标块数."""
    if isinstance(payload.get("rows"), list):
        arms = tuple(payload.get("run_metadata", {}).get("arms", ()))
        if not arms and payload["rows"]:
            arms = tuple(payload["rows"][0].get("arms", {}))
        refresh_preference_rules(payload["rows"])
        payload["metrics"] = aggregate(payload["rows"], arms)
        return 1
    count = 0
    for run in payload.get("runs", []):
        rows = run.get("rows", [])
        if not rows:
            continue
        arms = tuple(sorted({arm for row in rows for arm in row.get("arms", {})}))
        refresh_preference_rules(rows)
        run["metrics"] = aggregate(rows, arms)
        count += 1
    return count


def main() -> int:
    """读取结果、重算偏好 embedding 并写出新文件."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--embedder", choices=("tei", "ollama"), default="tei")
    parser.add_argument("--embedding-base-url", default=None)
    parser.add_argument("--embedding-model", default=None)
    parser.add_argument("--embedding-dim", type=int, default=None)
    parser.add_argument(
        "--rules-only",
        action="store_true",
        help="只重算确定性规则与指标，不调用 embedding 服务",
    )
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    source = Path(args.results)
    payload = json.loads(source.read_text(encoding="utf-8"))
    rows, location = rows_from_payload(payload)
    updated = 0
    fingerprint = None
    if not args.rules_only:
        embedder = make_embedder(
            args.embedder,
            base_url=args.embedding_base_url,
            model=args.embedding_model,
            dimension=args.embedding_dim,
        )
        if embedder is None:
            parser.error("embedder must not be none")
        updated = refresh_preference_embeddings(rows, embedder)
        fingerprint = embedder.fingerprint
    rule_updates = refresh_preference_rules(rows)
    metric_blocks = recompute_metrics(payload)
    payload.setdefault("derived_scoring", {})["preference_rule_version"] = RULE_SCORE_VERSION
    payload["derived_scoring"]["rules_only"] = bool(args.rules_only)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _logger.info(
        "preference scoring refreshed",
        location=location,
        embedding_updated=updated,
        rule_updated=rule_updates,
        metric_blocks=metric_blocks,
        fingerprint=fingerprint,
        output=str(output),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
