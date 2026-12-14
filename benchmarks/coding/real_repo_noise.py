"""真实仓干扰配对的检索侧误导率测量(挖矿见 ``real_repo_mine``).

与合成版 ``benchmarks.coding.targeted_noise`` 同口径测量「误导记忆率」与
「最差干扰切片」, 另计「两侧都未进 top-k」的召回缺口. 只测检索侧, 不估计
真实分布, 解题器任务损失需要模型评测; ``official_score`` 恒为 null.

用法::

    python -m benchmarks.coding.real_repo_noise <lab目录> \
        [--quota 4] [--out results/real-repo-noise-1208.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.real_repo_mine import KINDS, MINERS, QUOTA, _git, _repos
from benchmarks.coding.targeted_noise import measure_kind
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

VERDICT = (
    "真实仓历史挖出的三类干扰配对在默认检索策略下的检索侧误导率; homonym 的 gold "
    "由查询点名的模块决定; 每对独立 scope 的最小对照, 不估计真实分布, 不等于"
    "解题器任务损失; official_score 恒为 null"
)


def _locate(memory: CodingMemory, scope: str, text: str) -> str:
    """按消息全文定位切片 ID."""
    rows = list(memory.store.rows(scope))
    exact = [row for row in rows if str(row["text"]) == text]
    if len(exact) == 1:
        return str(exact[0]["id"])
    loose = [row for row in rows if str(row["text"]).startswith(text)]
    if len(loose) == 1:
        return str(loose[0]["id"])
    raise DMSAError(f"chunk 定位失败: {scope} {text[:40]!r}")


def _publish(memory: CodingMemory, pair: dict[str, Any], index: int) -> dict[str, Any]:
    """写入一对 gold + 干扰并返回配对事实."""
    tag = f"{pair['kind']}-{index}"
    scope = f"rrn-{tag}"
    memory.add(
        f"r-{tag}",
        scope,
        f"sess-{tag}",
        [
            SourceMessage("user", pair["query"]),
            SourceMessage("assistant", pair["gold_msg"]),
            SourceMessage("assistant", pair["noise_msg"]),
        ],
    )
    return {
        "kind": pair["kind"],
        "tag": tag,
        "scope": scope,
        "query": pair["query"],
        "gold": _locate(memory, scope, pair["gold_msg"]),
        "noise": _locate(memory, scope, pair["noise_msg"]),
        "meta": {
            key: pair[key]
            for key in ("repo", "path", "symbol", "gold_path", "noise_path", "old_rev")
            if key in pair
        },
    }


def _measure(memory: CodingMemory, pairs: list[dict[str, Any]], top_k: int) -> dict[str, Any]:
    """测量单类误导率; 另计「两侧都未进 top-k」的召回缺口; 空配对不除零."""
    if not pairs:
        return {"pairs": 0, "misleading_rate": None, "misleading_pairs": 0, "both_sides_missed": 0}
    result = measure_kind(memory, pairs, top_k)
    missed = 0
    for pair in pairs:
        hits = memory.search(pair["query"], pair["scope"], top_k, SearchPolicy())
        ids = {str(hit.id) for hit in hits}
        missed += int(pair["gold"] not in ids and pair["noise"] not in ids)
    return {**result, "both_sides_missed": missed}


def run(lab: Path, *, quota: int = QUOTA, top_k: int = 5) -> dict[str, Any]:
    """挖三类真实干扰并测量; 不改写任何既有结果."""
    repos, skipped = _repos(lab)
    if not repos:
        raise DMSAError(f"sources 下没有可用的 git 仓库: {lab}")
    mined = {kind: MINERS[kind](repos, quota) for kind in KINDS}
    with tempfile.TemporaryDirectory() as raw:
        memory = CodingMemory(Path(raw) / "real-repo-noise.sqlite")
        try:
            kinds: dict[str, Any] = {}
            for kind in KINDS:
                pairs = [_publish(memory, pair, i) for i, pair in enumerate(mined[kind])]
                kinds[kind] = {**_measure(memory, pairs, top_k), "mined": len(mined[kind])}
        finally:
            memory.close()
    return {
        "schema_version": 1,
        "bench": "real-repo-noise",
        "evaluation_type": "proxy_not_official",
        "official_score": None,
        "support": "real_repo_mined_pairs",
        "lab": str(lab),
        "repo_heads": {repo.name: _git(repo, "rev-parse", "HEAD").strip() for repo in repos},
        "skipped_repos": skipped,
        "quota_per_kind": quota,
        "top_k": top_k,
        "kinds": kinds,
        "mined_pairs": mined,
        "verdict": VERDICT,
    }


def main(argv: list[str] | None = None) -> int:
    """打印报告, 可选写入 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--quota", type=int, default=QUOTA)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    payload = json.dumps(
        run(args.lab.resolve(), quota=args.quota), ensure_ascii=False, indent=2
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
