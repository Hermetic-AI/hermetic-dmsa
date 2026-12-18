"""对照公开历史题的原文与问句。交接题仅从验收记录还原编号。"""

from __future__ import annotations

import json
import sys
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

from m5_run import HERE, content, sha, store


def clean(text: str) -> str:
    """将空格、标点、英文大小写和全半角差异归一化。"""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def index(path: Path) -> dict[str, dict[str, set[str]]]:
    """区分相同题号、消息、问题、写入序列和整对事件。"""
    result: dict[str, dict[str, set[str]]] = {
        kind: defaultdict(set) for kind in ("id", "message", "question", "chain", "pair")
    }
    for row in path.read_text("utf8").splitlines():
        if not row.strip():
            continue
        case = json.loads(row)
        key = case["case_id"]
        if key in result["id"]:
            sys.exit(f"重复题号 {key}")
        result["id"][key].add(key)
        pairs = []
        for side in (case["left"], case["right"]):
            texts = [clean(m["content"]) for a in side["adds"] for m in a["messages"]]
            queries = [clean(s["request"]["query"]) for s in side["searches"]]
            for text in texts:
                result["message"][text].add(key)
            for q in queries:
                result["question"][q].add(key)
            result["chain"][json.dumps(texts)].add(key)
            pairs.append((texts, queries))
        result["pair"][json.dumps(sorted(pairs))].add(key)
    return result


def overlap() -> dict[str, Any]:
    """核对五批已见题，对不能比较原文的批次只报告可核对项。"""
    new = HERE / "new/cases.jsonl"
    assert sha(new) == content(HERE / "approval.json")["inputs"][0]
    current = index(new)
    assert len(current["id"]) == 240
    folder = Path("benchmarks/memory_api")
    known = {
        "dev": folder / "data/cases.jsonl",
        "v2": folder / "eval06_delivery/v2/dev_cases.jsonl",
        "confirmation": folder / "data/confirmation_cases.jsonl",
        "extra": folder / "data/confirmation_extra_cases.jsonl",
        "smoke7": Path(tempfile.gettempdir()) / "dmsa05/holdout-smoke-7/cases.jsonl",
    }
    comparison = {}
    for label, path in known.items():
        other = index(path)
        comparison[label] = {
            "pairs": len(other["id"]),
            "sha256": sha(path),
            "same": {k: len(set(rows) & set(other[k])) for k, rows in current.items()},
        }
    handoff = content(HERE / "sealed/seed-plan.json")
    inverse = {v: k for k, v in content(HERE / "sealed/resumed.json")["smoke_mapping"].items()}
    ids = {
        f"cf-holdout-{inverse[family]}-{lang}-{i:02d}-20261215"
        for i, (family, lang) in enumerate(zip(handoff["family"], handoff["language"], strict=True))
    }
    assert len(ids) == 32
    return {
        "new_sha256": sha(new),
        "public": comparison,
        "new_reused_by_multiple_pairs": {
            k: sum(len(s) > 1 for s in rows.values()) for k, rows in current.items()
        },
        "handoff_same_ids": len(ids & set(current["id"])),
        "handoff_text_checked": False,
        "loan_text_checked": False,
        "semantic_similarity_checked": False,
    }


if __name__ == "__main__":
    result = overlap()
    store(Path(sys.argv[1]), result)
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
