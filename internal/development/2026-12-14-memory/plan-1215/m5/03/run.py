"""M5 03 专项。本地固定小池与 HTTP 成对运行，另存逐次预算和交付记录。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import tempfile
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict, replace
from itertools import combinations
from pathlib import Path

from observe import http, latency, module_run, sources
from probes import ARMS, HEAD, NOISE, RULE, TRIP, Probe, Record, cases, check, digest, weigh

import dmsa
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.kernel.evidence_render import source_header
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT
from dmsa.memory.kernel.support_nodes import Node

HERE = Path(__file__).resolve().parent
FROZEN = "975ced550df7a18c621ccb47b75453df553f4b2ddfe236acefc5ff2f11b5bda4"


def fingerprint() -> str:
    """仅核对导入的产品源码，禁止误用已安装的其他版本。"""
    root = Path(dmsa.__file__).resolve().parents[2]
    paths = sorted((root / "src").rglob("*.py"), key=lambda p: p.as_posix())
    raw = "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root).as_posix()}\n"
        for p in paths
    )
    sha = hashlib.sha256(raw.encode()).hexdigest()
    check(sha == FROZEN, "产品源码与 M4 最终摘要不一致")
    return sha


def oracle(case: Probe, blocks: dict[int, str]) -> Record:
    """独立查四行的完整可行子集，不调用产品的建组、要素识别或优化器。"""
    valid = []
    for n in range(1, min(case.top_k, len(blocks)) + 1):
        for ids in combinations(sorted(blocks), n):
            chars, tokens = weigh("\n\n".join(blocks[i] for i in ids))
            if chars <= case.chars and tokens <= case.tokens and set(ids).issuperset(case.required):
                valid.append(ids)
    return {"feasible": bool(valid), "witness": valid[0] if valid else None}


def pair(case: Probe, sides: Record) -> Record:
    """同池指经闸门后、进入不同挑选器的有序 ID、分数、来源头与正文完全一致。"""
    left, right = (sides[arm] for arm in ARMS)
    same = left["pool_digest"] == right["pool_digest"]
    check(left.get("source_ids") == right.get("source_ids"), "两侧写入原件不一致")
    check(case.policy(ARMS[0]) == replace(case.policy(ARMS[1]), evidence_sets=0), "预算未对齐")
    return {"case": asdict(case), "same_pool": same, **sides}


def small(path: Path) -> list[Record]:
    """直接登记结论依赖两个前提。噪声前置与末置，分别检查六档预算。"""
    base = Probe("fixed", (HEAD, NOISE, RULE, TRIP), (0, 2, 3), noise=(1,))
    records = []
    with closing(CodingMemory(path, policy=base.policy(ARMS[0]))) as mem:
        for i, text in enumerate(base.texts):
            mem.add(str(i), "test", "s", [SourceMessage("user", text)])
        refs = sources(mem, base)
        nodes = {i: Node.line("test", mid, base.texts[i]) for i, mid in refs.values()}
        mem.register_support("test", nodes[0], [nodes[2], nodes[3]], origin=ORIGIN_EXPLICIT)
        blocks = {
            refs[row["id"]][0]: source_header(dict(row)) + row["text"]
            for row in mem.store.rows_by_ids("test", tuple(refs))
        }
        chars, tokens = weigh("\n\n".join(blocks[i] for i in base.required))
        for label, order in [("crowded", (0, 1, 2, 3)), ("last", (0, 2, 3, 1))]:
            for name, k, c, t in [
                ("wide", 4, 2000, 512),
                ("slots", 3, 2000, 512),
                ("short", 2, 2000, 512),
                ("exact", 4, chars, tokens),
                ("char_minus", 4, chars - 1, tokens),
                ("token_minus", 4, chars, tokens - 1),
            ]:
                case = replace(base, name=f"{label}/{name}", top_k=k, chars=c, tokens=t)
                sides = {arm: module_run(mem, case, arm, order) for arm in ARMS}
                for side in sides.values():
                    check(
                        all(blocks[i] in side["contents"] for i in side["whole"]),
                        "实际完整块与独立计费不一致",
                    )
                row = pair(case, sides)
                check(row["same_pool"], "固定池不一致")
                check(
                    [2, 3] in sides[ARMS[1]]["proofs"].get(0, [])
                    or [3, 2] in sides[ARMS[1]]["proofs"].get(0, []),
                    "依赖未生效",
                )
                records.append({**row, **oracle(case, blocks)})
    return records


def summarize(rows: Sequence[Record]) -> Record:
    """分别记录覆盖、拒绝、夹带、超限及胜负，不计算综合分。"""
    result: Record = {"n": len(rows), "same_pool": sum(r["same_pool"] for r in rows)}
    for arm in ARMS:
        sides = [r[arm] for r in rows]
        stats: Record = {
            k: sum(bool(s[k]) for s in sides)
            for k in (
                "required",
                "within_required",
                "optional",
                "clean",
                "noise",
                "stale",
                "invalid",
                "partial",
                "orphan",
                "budget_ok",
            )
        }
        stats["optional_n"] = sum(bool(r["case"]["optional"]) for r in rows)
        stats["noise_n"] = sum(bool(r["case"]["noise"]) for r in rows)
        stats["forbidden_n"] = sum(bool(r["case"]["forbidden"]) for r in rows)
        stats["hot_ms"] = latency([v for s in sides for v in s.get("hot_ms", [])])
        result[arm] = stats
    for metric in ("required", "within_required", "optional", "noise", "clean", "orphan"):
        delta = [
            int(bool(r[ARMS[1]][metric])) - int(bool(r[ARMS[0]][metric]))
            for r in rows
            if r["same_pool"] and (metric not in {"optional", "noise"} or r["case"][metric])
        ]
        result[metric + "_paired"] = {
            "up": delta.count(1),
            "down": delta.count(-1),
            "tie": delta.count(0),
        }
    return result


def main() -> None:
    """一键运行。任意技术异常中断，避免把不完整结果当成比较。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hot", type=int, default=3)
    parser.add_argument("--out", type=Path, default=HERE / "results.json")
    args = parser.parse_args()
    check(args.hot >= 0 and os.getenv("PYTHONHASHSEED") == "0", "需固定哈希种子 0 和非负热跑次数")
    probes: list[Probe] = []
    aliases = {}
    unique: dict[str, Probe] = {}
    for case in cases():
        key = digest([case.texts, case.query, case.top_k, case.chars, case.tokens])
        if key in unique:
            check(replace(case, name=unique[key].name) == unique[key], "相同输入出现不同预期")
            aliases[case.name] = unique[key].name
        else:
            unique[key] = case
            probes.append(case)
    check(len({c.name for c in probes}) == len(probes), "重复用例")
    result: Record = {
        "official_score": None,
        "aliases": aliases,
        "python": platform.python_version(),
        "product_sha256": fingerprint(),
        "input_sha256": digest([asdict(c) for c in probes]),
        "script_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(HERE.glob("*.py"))
        },
        "policies": {arm: asdict(probes[0].policy(arm)) for arm in ARMS},
        "hot_repeats": args.hot,
    }
    with tempfile.TemporaryDirectory(prefix="m5-03-") as temp:
        root = Path(temp)
        module = small(root / "module.db")
        network = []
        for i, case in enumerate(probes):
            arms = ARMS if i % 2 == 0 else ARMS[::-1]
            sides = {a: http(root / f"{i}-{a}.db", case, a, args.hot) for a in arms}
            network.append(pair(case, sides))
    sets = {
        "module": module,
        "module_possible": [r for r in module if r["feasible"]],
        "module_impossible": [r for r in module if not r["feasible"]],
        "seen": network[:2],
        "synthetic": network[2:],
        "citation": [r for r in network if r["case"]["name"].split("/")[0] in {"edge", "citation"}],
        "trip": [
            r
            for r in network[2:]
            if r["case"]["name"].split("/")[0]
            not in {"gap", "budget", "citation", "amount", "edge"}
        ],
    }
    result.update(summary={k: summarize(v) for k, v in sets.items()}, module=module, http=network)
    check(fingerprint() == result["product_sha256"], "运行期间产品变动")
    check(all(row["same_pool"] for row in network), "存在不同池，停止对照")
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
