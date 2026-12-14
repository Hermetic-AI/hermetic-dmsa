"""按题型分层抽取冻结证据子集，控制模型对照成本.

同一 ``question_id`` 的所有臂一起保留，保证配对比较；按题型设定配额，
在可用算力下优先覆盖全部题型而不是只跑数据集前段。
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.evidence_sample")


def stratified_ids(
    lines: list[dict[str, Any]],
    per_type: int,
    *,
    seed: int = 20261206,
    total: int = 0,
) -> list[str]:
    """按题型均匀抽取 question_id；同题所有臂一起保留.

    ``total>0`` 时在各题型间按配额继续轮转，直到达到总题数或覆盖全部题目；
    每类最多 ``per_type`` 题。
    """
    by_type: dict[str, list[str]] = defaultdict(list)
    seen: set[str] = set()
    for line in lines:
        qid = str(line["question_id"])
        if qid in seen:
            continue
        seen.add(qid)
        by_type[str(line["question_type"])].append(qid)
    rng = random.Random(seed)
    pools: dict[str, list[str]] = {}
    for question_type, ids in sorted(by_type.items()):
        values = list(ids)
        rng.shuffle(values)
        pools[question_type] = values[:per_type]
    selected: list[str] = []
    position: Counter[str] = Counter()
    types = sorted(pools)
    while True:
        added = False
        for question_type in types:
            index = position[question_type]
            pool = pools[question_type]
            if index < len(pool) and (not total or len(selected) < total):
                selected.append(pool[index])
                position[question_type] += 1
                added = True
            if total and len(selected) >= total:
                return selected
        if not added:
            return selected


def sample_lines(lines: list[dict[str, Any]], ids: list[str]) -> list[dict[str, Any]]:
    """按选定 id 过滤，保留原始行顺序."""
    wanted = set(ids)
    return [line for line in lines if str(line["question_id"]) in wanted]


def main() -> int:
    """命令行入口."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--per-type", type=int, default=20)
    parser.add_argument("--total", type=int, default=120)
    parser.add_argument("--seed", type=int, default=20261206)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    if args.per_type <= 0:
        parser.error("--per-type must be positive")
    path = Path(args.evidence)
    lines = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    ids = stratified_ids(lines, args.per_type, seed=args.seed, total=args.total)
    selected = sample_lines(lines, ids)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in selected),
        encoding="utf-8",
    )
    counts = Counter(str(line["question_type"]) for line in selected)
    _logger.info(
        "evidence sample written",
        questions=len(ids),
        lines=len(selected),
        by_type=dict(counts),
        output=str(output),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
