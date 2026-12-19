"""独立冻结新提取，不向模型传递字段标注、标准答案或旧评分。"""

from __future__ import annotations

import ast
import json
import time
from pathlib import Path

from benchmarks.comparison.domain_extract import extract_events
from benchmarks.comparison.embedding import CHAT, digest
from benchmarks.p6.control import read
from benchmarks.p6.refine import DEST, fingerprint
from benchmarks.p6.run import OUT, SHA, cases
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

ROOT = OUT.parent / "p6-domain"
ENGINE = Path(__file__).parent.parent / "comparison"


def baseline() -> tuple[list[Json], list[Json], str]:
    """核对四组历史记录及其评分协议。"""
    data = cases()
    rows = read(DEST / "paired.jsonl")
    model = digest(CHAT, 30)
    prev = fingerprint(
        [
            Path(__file__).with_name("refine.py"),
            ENGINE / "condition_program.py",
            ENGINE / "revision_graph.py",
            OUT / "paired.jsonl",
            OUT / "control.jsonl",
        ]
    )
    if len(data) != len(rows) or any(
        (x["sha"], x["model"], x["id"], x["version"]) != (SHA, model, c["id"], prev)
        for c, x in zip(data, rows, strict=True)
    ):
        raise ConsoleError("历史记录不匹配")
    # 首次提取后仅给提示词源码换行，语法树（含全部提示词常量）须与原快照严格相同。
    extractor = ENGINE / "domain_extract.py"
    frozen = ROOT / "extractor.snapshot.txt"
    if frozen.exists() and ast.dump(ast.parse(frozen.read_bytes())) == ast.dump(
        ast.parse(extractor.read_bytes())
    ):
        extractor = frozen
    signature = fingerprint([extractor, ENGINE / "semantic_revision.py", DEST / "paired.jsonl"])
    return data, rows, signature


def main() -> None:
    """按题保存 P3.4 与 P3.5 共享输入。"""
    data, _, signature = baseline()
    ROOT.mkdir(exist_ok=True)
    path = ROOT / "inputs.jsonl"
    done = read(path) if path.exists() else []
    if any(r["signature"] != signature or r["id"] != data[i]["id"] for i, r in enumerate(done)):
        raise ConsoleError("提取版本不一致")
    with path.open("a", encoding="utf8") as f:
        for case in data[len(done) :]:
            start = time.perf_counter()
            bundle = extract_events(case["query"], case["texts"])
            row = {
                "id": case["id"],
                "signature": signature,
                "bundle": bundle,
                "seconds": time.perf_counter() - start,
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
