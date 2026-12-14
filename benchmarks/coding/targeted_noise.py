"""同名异义 / 过时版本 / 相反条件三类针对性噪声的误导测量.

每类构造一对最小合成语料: 一条正确切片(gold)与一条高词面重合的针对性干扰
切片(noise), 默认策略下同题检索, 统计「误导记忆率」(干扰排在正确切片之前
或正确切片缺席)与「最差噪声切片」(取得最好名次的干扰). 干扰均不带取代/条件
标记, 对应真实语料里挖出的无标注干扰; 各开关自身的判别机制由
``benchmarks.coding.switch_replay`` 单独测量, 这里不重复.

合成语料只证明三类干扰可判别、可复现, 不估计真实分布; ``official_score`` 恒为
null, 检索侧误导率不等于解题器被误导的任务损失(后者需要模型评测).

用法::

    python -m benchmarks.coding.targeted_noise [--out results/targeted-noise-1208.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

TOP_K = 5
TAGS = ("a", "b")
KINDS = ("homonym", "outdated", "opposite_condition")
SUPPORT = "synthetic_mechanism_only"
VERDICT = (
    "三类针对性干扰(同名异义/过时版本/相反条件)在合成语料上的检索侧误导率与"
    "最差噪声切片; 只证明干扰可判别, 不估计真实分布, 不声称任务成功率影响"
)


def _chunk(memory: CodingMemory, scope: str, prefix: str) -> str:
    """按正文前缀定位切片稳定 ID."""
    for row in memory.store.rows(scope):
        if str(row["text"]).startswith(prefix):
            return str(row["id"])
    raise DMSAError(f"chunk not found: {scope} {prefix!r}")


def _pair(
    memory: CodingMemory,
    kind: str,
    tag: str,
    query_msg: str,
    query: str,
    gold_msg: str,
    gold_prefix: str,
    noise_msg: str,
    noise_prefix: str,
) -> dict[str, Any]:
    """写入一条 gold + 一条 noise 并返回配对事实."""
    scope = f"tn-{kind}-{tag}"
    memory.add(
        f"r-{kind}-{tag}",
        scope,
        f"sess-{kind}-{tag}",
        [
            SourceMessage("user", query_msg),
            SourceMessage("assistant", gold_msg),
            SourceMessage("assistant", noise_msg),
        ],
    )
    return {
        "kind": kind,
        "tag": tag,
        "scope": scope,
        "query": query,
        "gold": _chunk(memory, scope, gold_prefix),
        "noise": _chunk(memory, scope, noise_prefix),
    }


def homonym(memory: CodingMemory, tag: str) -> dict[str, Any]:
    """同名异义: 相同 make_key 标识符, 不同模块语义."""
    return _pair(
        memory,
        "homonym",
        tag,
        f"缓存键 make_key 生成 修复 {tag}",
        "缓存键 make_key 生成 修复",
        f"make_key 生成修复: 键必须包含 revision 后缀 {tag}\n"
        f"```python path=src/cache_{tag}.py\n"
        f"def make_key():\n    return revision_key()\n```\n",
        "make_key 生成修复: 键必须包含 revision 后缀",
        f"make_key 生成实现: 键使用会话 id 后缀 {tag}\n"
        f"```python path=src/remote/session_{tag}.py\n"
        f"def make_key():\n    return session_key()\n```\n",
        "make_key 生成实现: 键使用会话 id 后缀",
    )


def outdated(memory: CodingMemory, tag: str) -> dict[str, Any]:
    """过时版本: 同一模块的旧版修法, 无取代标记."""
    return _pair(
        memory,
        "outdated",
        tag,
        f"handle 版本比较 修复 {tag}",
        "handle 版本比较 修复",
        f"handle 版本比较修复(当前 v2): 用 check_version {tag}\n"
        f"```python path=src/handle_{tag}.py\n"
        f"def handle():\n    return check_version()\n```\n",
        "handle 版本比较修复(当前 v2)",
        f"handle 版本比较修复(旧版 v1 已废弃): 用 check_version_v1 {tag}\n"
        f"```python path=src/handle_{tag}.py\n"
        f"def handle():\n    return check_version_v1()\n```\n",
        "handle 版本比较修复(旧版 v1 已废弃)",
    )


def opposite_condition(memory: CodingMemory, tag: str) -> dict[str, Any]:
    """相反条件: 同一症状, 相反触发条件."""
    return _pair(
        memory,
        "opposite_condition",
        tag,
        f"重试 retries 为零 失败 修复 {tag}",
        "重试 retries 为零 失败 修复",
        f"重试 retries==0 时立即失败, 修复: 引入退避重试 {tag}\n"
        f"```python path=src/retry_{tag}.py\n"
        f"def retry():\n    return backoff()\n```\n",
        "重试 retries==0 时立即失败",
        f"重试 retries>0 时才失败, 修复: 无需退避重试 {tag}\n"
        f"```python path=src/retry_{tag}.py\n"
        f"def retry():\n    return no_backoff()\n```\n",
        "重试 retries>0 时才失败",
    )


BUILDERS = {
    "homonym": homonym,
    "outdated": outdated,
    "opposite_condition": opposite_condition,
}


def _ranks(hits: list[Any], gold: str, noise: str) -> tuple[int, int]:
    """返回 (gold 名次, noise 名次), 0 表示未进 top-k."""
    positions = {hit.id: rank for rank, hit in enumerate(hits, 1)}
    return positions.get(gold, 0), positions.get(noise, 0)


def measure_kind(
    memory: CodingMemory,
    pairs: list[dict[str, Any]],
    top_k: int = TOP_K,
) -> dict[str, Any]:
    """统计单类干扰的误导记忆率与名次分布."""
    misleading = 0
    gold_hits = 0
    gold_ranks: list[int] = []
    noise_ranks: list[int] = []
    worst: dict[str, Any] | None = None
    for pair in pairs:
        hits = memory.search(pair["query"], pair["scope"], top_k, SearchPolicy())
        gold_rank, noise_rank = _ranks(hits, pair["gold"], pair["noise"])
        gold_ranks.append(gold_rank)
        noise_ranks.append(noise_rank)
        gold_hits += int(gold_rank > 0)
        if noise_rank > 0 and (gold_rank == 0 or noise_rank < gold_rank):
            misleading += 1
        if noise_rank > 0 and (worst is None or noise_rank < worst["noise_rank"]):
            worst = {
                "kind": pair["kind"],
                "tag": pair["tag"],
                "noise_rank": noise_rank,
                "gold_rank": gold_rank,
                "noise_id": pair["noise"],
                "query": pair["query"],
            }
    count = len(pairs)
    return {
        "pairs": count,
        "misleading_rate": round(misleading / count, 4),
        "misleading_pairs": misleading,
        "gold_recall_at_k": round(gold_hits / count, 4),
        "mean_gold_rank": round(sum(gold_ranks) / count, 3),
        "mean_noise_rank": round(sum(noise_ranks) / count, 3),
        "worst_noise": worst,
    }


def run(top_k: int = TOP_K) -> dict[str, Any]:
    """三类各写一对语料并测量; 不改写任何既有结果."""
    with tempfile.TemporaryDirectory() as raw:
        memory = CodingMemory(Path(raw) / "targeted-noise.sqlite")
        try:
            kinds: dict[str, Any] = {}
            all_pairs: list[dict[str, Any]] = []
            for kind, builder in BUILDERS.items():
                pairs = [builder(memory, tag) for tag in TAGS]
                all_pairs.extend(pairs)
                kinds[kind] = measure_kind(memory, pairs, top_k)
            overall_pairs = [
                dict(p, kind=p["kind"]) for p in all_pairs
            ]
            overall = measure_kind(memory, overall_pairs, top_k)
        finally:
            memory.close()
    return {
        "schema_version": 1,
        "bench": "targeted-noise",
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "support": SUPPORT,
        "top_k": top_k,
        "kinds": kinds,
        "overall": {
            "pairs": overall["pairs"],
            "misleading_rate": overall["misleading_rate"],
            "misleading_pairs": overall["misleading_pairs"],
        },
        "worst_noise_slice": overall["worst_noise"],
        "verdict": VERDICT,
    }


def main(argv: list[str] | None = None) -> int:
    """打印报告, 可选写入 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    payload = json.dumps(run(), ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
