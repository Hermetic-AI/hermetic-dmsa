"""P6.1 全历史固定候选，选择器与答题模型均不读取金标。"""

from __future__ import annotations

import json
from pathlib import Path
from time import perf_counter

import httpx

from benchmarks.comparison.domain_extract import extract_events
from benchmarks.comparison.domain_program import domain_view
from benchmarks.comparison.embedding import CHAT, digest
from benchmarks.comparison.field_revision import resolve
from benchmarks.comparison.revision_graph import verified_view
from benchmarks.comparison.semantic_revision import semantic_view
from benchmarks.p6.run import answer, normalize
from benchmarks.p61.data import GROUPS, OUT, cases, check
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def save(path: Path, result: Json) -> None:
    """按题原子写回，断点只复用同协议结果。"""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False), "utf8")
    tmp.replace(path)


def select(
    query: str, texts: dict[int, str], fields: dict[int, list[Json]], row: Json, path: Path
) -> None:
    """同题共享一次语义判断和一次字段提取。"""
    if "audit" not in row:
        audit: Json = {}
        start = perf_counter()
        semantic_view(query, texts, None, audit)
        row["audit"] = audit["semantic_revision"]
        row["semantic_s"] = perf_counter() - start
        save(path, row)
    if "bundle" not in row:
        start = perf_counter()
        row["bundle"] = extract_events(query, texts)
        row["extract_s"] = perf_counter() - start
        save(path, row)
    audit = row["audit"]
    for group in GROUPS:
        trace: Json = {}
        if group == "P2":
            links = resolve(query, fields, texts, None)
            hidden = {x["hidden"] for x in links}
            trace["links"] = links
        elif group == "P3":
            hidden = set(audit.get("hidden", []))
        elif group in ("P3.2", "P3.3"):
            hidden = verified_view(query, texts, None, audit, trace, group == "P3.3")
        else:
            hidden = domain_view(query, texts, None, audit, row["bundle"], trace, group == "P3.5")
        row[group] = {"keep": [i for i in texts if i not in hidden], "trace": trace}
    save(path, row)


def evaluate(case: Json, meta: Json, path: Path) -> None:
    """仅当同题保留的有序来源完全相同才复用一次生成。"""
    row: Json = {"id": case["id"], "meta": meta, "answers": {}}
    if path.exists():
        row = json.loads(path.read_text("utf8"))
        if row["id"] != case["id"] or row["meta"] != meta:
            raise ConsoleError("旧检查点不匹配")
        if row.get("done"):
            return
    select(case["query"], case["texts"], case["fields"], row, path)
    for g in GROUPS:
        kept = row[g]["keep"]
        key = ",".join(map(str, kept))
        if key not in row["answers"]:
            row["answers"][key] = answer(case["query"], [case["texts"][i] for i in kept])
            save(path, row)
        pred = row["answers"][key]
        target = set(case["keep"])
        row[g].update(
            prediction=pred,
            correct=normalize(pred) == normalize(case["gold"]),
            exact=set(kept) == target,
            lost=bool(target - set(kept)),
            noise=bool(set(kept) - target),
        )
    row["done"] = True
    save(path, row)


def main() -> None:
    """交错不同类型，避免前半轮只看到一种类型。"""
    data = cases()
    meta = check()
    if meta["model"] != CHAT or digest(CHAT, 30) != meta["digest"]:
        raise ConsoleError("模型与冻结记录不匹配")
    folder = OUT / "cases"
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        for n in range(40):
            case = data[((n * 13 + 31) % 40) * 3 + i]
            for attempt in range(3):
                try:
                    evaluate(case, meta, folder / (case["id"] + ".json"))
                    break
                except (httpx.HTTPError, ConsoleError, ValueError) as exc:
                    if attempt == 2:
                        raise ConsoleError(f"题目失败 {case['id']}") from exc


if __name__ == "__main__":
    main()
