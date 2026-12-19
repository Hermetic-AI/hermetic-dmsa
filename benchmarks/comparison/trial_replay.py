"""固定开发样例的配对消融，结果只保存序号与排名。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from benchmarks.comparison.embedding import LocalEmbedding
from dmsa.errors import ConfigError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, capture_search, retrieval_trial

SOURCE = Path(__file__).with_name("dev-retrieval-18.json")


def replay() -> dict[str, Any]:
    """只读取指定的开发数据，所有对照使用同一套已校验的本机权重。"""
    payload = json.loads(SOURCE.read_text(encoding="utf8"))
    model = LocalEmbedding("qwen3-onnx", 30)
    if model.fingerprint != payload["model_fingerprint"]:
        raise ConfigError("开发样例与当前模型指纹不符")
    policy = SearchPolicy(scope_revision=1, support_state=1, cjk_bigrams=True, max_tokens=1200)
    memory = CodingMemory(":memory:", policy=policy, embedder=model)
    output: dict[str, Any] = {}
    try:
        docs = payload["source_documents"]
        for i, text in enumerate(docs, 1):
            memory.add(f"d{i}", "u", f"s{i}", [SourceMessage("user", text)])
        keys = {
            row[0]: docs.index(row[1]) + 1
            for row in memory.store.db.execute("SELECT id,text FROM chunks")
        }
        for label, grouped, temporal in [
            ("control", False, False),
            ("grouped", True, False),
            ("temporal", False, True),
            ("joint", True, True),
        ]:
            rows = []
            with retrieval_trial(grouped=grouped, temporal=temporal):
                for index, item in enumerate(payload["results"], 1):
                    with capture_search() as trace:
                        hits = memory.search(item["query"], "u", 5)
                    ranks = [keys[h.id] for h in hits]
                    gold = item["target"]
                    stages = {
                        e.stage: e.ids.index(cid) + 1 if cid in e.ids else None
                        for cid, pos in keys.items()
                        if pos == gold
                        for e in trace[0]
                        if e.stage.startswith("rank.")
                    }
                    rows.append(
                        {
                            "case": index,
                            "target": gold,
                            "delivery": ranks,
                            "positions": stages,
                            "reasons": [e.reason for e in trace[0] if e.reason],
                        }
                    )
            known = [r for r in rows if r["target"]]
            output[label] = {
                "known": len(known),
                "first": sum(r["target"] in r["delivery"][:1] for r in known),
                "five": sum(r["target"] in r["delivery"] for r in known),
                "rows": rows,
            }
        return {"official_score": None, "model": model.fingerprint, "groups": output}
    finally:
        memory.close()


if __name__ == "__main__":
    sys.stdout.write(json.dumps(replay(), ensure_ascii=False, indent=2) + "\n")
