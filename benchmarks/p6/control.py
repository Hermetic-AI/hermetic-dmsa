"""保留全部原件的对照。复用已有同题同输入答案，不改写冻结对照。"""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.comparison.embedding import CHAT, digest
from benchmarks.p6.run import OUT, SHA, answer, cases, normalize
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def control(case: Json, row: Json) -> Json:
    """只在两组均修改了证据时生成新的短答。"""
    keep = list(case["texts"])
    source = next((label for label in ("P2", "P3") if row[label]["keep"] == keep), None)
    pred = (
        row[source]["prediction"] if source else answer(case["query"], list(case["texts"].values()))
    )
    return {
        "keep": keep,
        "prediction": pred,
        "reused": source,
        "correct": normalize(pred) == normalize(case["gold"]),
        "lost": False,
        "noise": case["keep"] != keep,
        "exact": case["keep"] == keep,
    }


def read(path: Path) -> list[Json]:
    """读取已落盘的题目。"""
    return [json.loads(line) for line in path.read_text("utf8").splitlines()]


def main() -> None:
    """校验模型和题目顺序，禁止混入不同版本。"""
    rows = read(OUT / "paired.jsonl")
    data = cases()
    if len(data) != len(rows) or {r["model"] for r in rows} != {digest(CHAT, 30)}:
        raise ConsoleError("运行未完成或模型不匹配")
    output = OUT / "control.jsonl"
    previous = read(output) if output.exists() else []
    with output.open("a", encoding="utf8") as f:
        for j, (case, row) in enumerate(zip(data, rows, strict=True)):
            if row["id"] != case["id"] or row["sha"] != SHA:
                raise ConsoleError("题目版本不同")
            meta = {k: row[k] for k in ("id", "model", "sha", "protocol")}
            if j < len(previous):
                if any(previous[j].get(k) != v for k, v in meta.items()):
                    raise ConsoleError("对照记录不同")
                continue
            f.write(json.dumps({**meta, "all": control(case, row)}, ensure_ascii=False) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
