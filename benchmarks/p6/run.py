"""P6 逐题配对测量，候选固定，标注和预测分离。"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path

from benchmarks.comparison.embedding import CHAT, digest
from benchmarks.comparison.field_revision import resolve
from benchmarks.comparison.semantic_revision import generate, semantic_view
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

SOURCE = Path(__file__).with_name("cases.psv")
OUT = SOURCE.parents[1] / "results" / "p6-v1"
SHA = "ca3dd2700d65232a6a04d7d93c12804c672bf6031e4df3814a2a9298e71b6421"


def cases() -> list[Json]:
    """冻结题面。题号、领域、标签和答案不参与模型请求。"""
    content = SOURCE.read_text("utf8")
    if hashlib.sha256(content.encode()).hexdigest() != SHA:
        raise ConsoleError("专项题集与冻结版本不一致")
    out = []
    for line in content.splitlines()[1:]:
        key, domain, name, subject, query, keep, intent, gold, *raw = line.split("|")
        texts = {}
        fields = {}
        for pos, record in enumerate(raw, 1):
            value, _, quote = record.partition(":")
            texts[pos] = quote
            fields[pos] = [
                {
                    "name": name,
                    "subject": subject,
                    "value": value,
                    "quote": quote,
                    "kind": "enum",
                    "state": "bound",
                }
            ]
        out.append(
            {
                "id": key,
                "domain": domain,
                "query": query,
                "texts": texts,
                "fields": fields,
                "keep": list(map(int, keep)),
                "intent": intent,
                "gold": gold,
            }
        )
    return out


def normalize(text: str) -> list[str]:
    """忽略大小写、空白、列表顺序和末尾标点；不做子串命中。"""
    folded = unicodedata.normalize("NFKC", text).lower().strip("。.")
    return sorted(re.split("[,、;]", re.sub(r"\s+", "", folded)))


def answer(query: str, records: list[str]) -> str:
    """统一短答案协议，禁止向答题模型传入金标。"""
    prompt = (
        "只依据原件回答问题。只输出所问的值，不补充解释或单位，保留编号、日期、"
        "百分号以及名称本身的组成部分。多个值用逗号分隔。资料不足填未知。\n"
    )
    obj = generate(
        prompt + json.dumps({"query": query, "records": records}, ensure_ascii=False),
        {
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
            "additionalProperties": False,
        },
    )
    return str(obj["answer"])


def evaluate(case: Json) -> Json:
    """两组共享固定原件。只有证据列表不同才重新答题。"""
    texts = case["texts"]
    query = case["query"]
    links = resolve(query, case["fields"], texts, None)
    log: Json = {}
    start = time.perf_counter()
    hidden = semantic_view(query, texts, None, log)
    elapsed = time.perf_counter() - start
    row: Json = {
        "id": case["id"],
        "domain": case["domain"],
        "audit": log["semantic_revision"],
        "seconds": round(elapsed, 3),
        "links": links,
    }
    cache: dict[tuple[int, ...], str] = {}
    for label, removed in (("P2", {link["hidden"] for link in links}), ("P3", hidden)):
        kept = tuple(i for i in texts if i not in removed)
        if kept not in cache:
            cache[kept] = answer(query, [texts[i] for i in kept])
        pred = cache[kept]
        target = set(case["keep"])
        row[label] = {
            "keep": list(kept),
            "exact": set(kept) == target,
            "lost": bool(target - set(kept)),
            "noise": bool(set(kept) - target),
            "prediction": pred,
            "correct": normalize(pred) == normalize(case["gold"]),
        }
    return row


def main() -> None:
    """逐行落盘，续跑时检查模型及协议摘要。"""
    OUT.mkdir(exist_ok=True, parents=True)
    out = OUT / "paired.jsonl"
    fingerprint = digest(CHAT, 30)
    version = hashlib.sha256(
        b"".join(
            p.read_bytes()
            for p in (
                Path(__file__),
                SOURCE.parent.parent / "comparison" / "semantic_revision.py",
                SOURCE.parent.parent / "comparison" / "field_revision.py",
            )
        )
    ).hexdigest()
    done = set()
    if out.exists():
        for line in out.read_text("utf8").splitlines():
            entry = json.loads(line)
            if entry["model"] != fingerprint or entry["sha"] != SHA or entry["protocol"] != version:
                raise ConsoleError("回放版本不同")
            done.add(entry["id"])
    with out.open("a", encoding="utf8") as handle:
        for case in cases():
            if case["id"] in done:
                continue
            result = evaluate(case)
            result.update(sha=SHA, model=fingerprint, protocol=version)
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")
            handle.flush()


if __name__ == "__main__":
    main()
