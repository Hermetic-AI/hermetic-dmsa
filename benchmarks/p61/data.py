"""P6.1 题面解析、独立性检查、引文和答案一致性校验。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from benchmarks.p6.run import cases as old_cases
from benchmarks.p6.run import normalize
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

HERE = Path(__file__).parent
OUT = HERE.parent / "results" / "p61-v1"
GROUPS = ("P2", "P3", "P3.2", "P3.3", "P3.4", "P3.5")


def checksum(path: Path) -> str:
    """按文件原始字节冻结。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cases() -> list[Json]:
    """固定证据定义为直接支持答案的原始记录编号。"""
    prev = old_cases()
    queries = {x["query"] for x in prev}
    records = {t for x in prev for t in x["texts"].values()}
    result = []
    for j, block in enumerate((HERE / "stories.txt").read_text("utf8").strip().split("\n\n"), 1):
        header, *lines = block.splitlines()
        domain, kind, depth, subject, name = header[1:].split("|")
        texts: dict[int, str] = {}
        fields: dict[int, list[Json]] = {}
        targets = []
        for line in lines:
            if line.startswith("?"):
                query, keep, gold = line[1:].split("|")
                ids = list(map(int, keep.split(",")))
                proof = "".join(texts[i] for i in ids)
                if (
                    query in queries
                    or ids != sorted(set(ids))
                    or not all(v in "".join(normalize(proof)) for v in normalize(gold))
                ):
                    raise ConsoleError(f"问题或证据不一致 {j} {query} {proof}")
                queries.add(query)
                targets.append(tuple(ids))
                result.append(
                    {
                        "id": f"H{j:02}-{len(targets)}",
                        "story": f"H{j:02}",
                        "domain": domain,
                        "kind": kind,
                        "depth": int(depth),
                        "query": query,
                        "texts": texts,
                        "fields": fields,
                        "keep": ids,
                        "gold": gold,
                    }
                )
            else:
                value, _, quote = line.partition(":")
                if not quote or quote in records or not value or value not in quote or targets:
                    raise ConsoleError(f"原件有误 {j} {line}")
                records.add(quote)
                i = len(texts) + 1
                texts[i] = quote
                fields[i] = [
                    {
                        "name": name,
                        "subject": subject,
                        "value": value,
                        "quote": quote,
                        "kind": "enum",
                        "state": "bound",
                    }
                ]
        if len(set(targets)) != 3 or len(targets) != 3 or len(texts) <= int(depth):
            raise ConsoleError(f"场景覆盖不足 {j}")
    if len(result) != 120 or Counter(c["depth"] for c in result) != {0: 84, 3: 12, 4: 12, 5: 12}:
        raise ConsoleError("未达到预定题量与条件覆盖要求")
    return result


def check() -> Json:
    """确认测量前冻结的算法与题面。"""
    meta: Json = json.loads((HERE / "freeze.json").read_text("utf8"))
    if any(checksum(Path(p)) != sha for p, sha in meta["files"].items()):
        raise ConsoleError("冻结的算法或题集发生变化")
    return meta
