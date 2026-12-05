"""导出只含题目与许可历史的评审材料，用原文位置接收人工选择。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from benchmarks.coding.public_cases import COMMITS
from benchmarks.coding.public_history import history
from benchmarks.coding.public_history_checks import enrich


def packet(case: dict[str, Any], turns: list[dict[str, Any]]) -> dict[str, Any]:
    """按输入内容标识评审题，不向标注者提供目标提交、补丁、测试或解题结果。"""
    passages = [
        {
            "id": t["request_id"],
            "messages": [{"role": m["role"], "text": m["content"]} for m in t["messages"]],
        }
        for t in turns
    ]
    data = {"query": case["query"], "history": passages}
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    return {"review_id": hashlib.sha256(encoded).hexdigest(), **data}


def selected(lab: Path, case: dict[str, Any], turns: list[dict[str, Any]]) -> str | None:
    """缺标记为 None。核对标注员选中的原文、消息序号与半开字符区间。"""
    item = packet(case, turns)
    path = lab / "human-review" / (item["review_id"] + ".json")
    if not path.exists():
        return None
    label = json.loads(path.read_text("utf8"))
    if label["review_id"] != item["review_id"] or not str(label.get("reviewer") or "").strip():
        raise ValueError("missing reviewer or mismatched review packet")
    if label.get("decision") == "insufficient_history":
        return ""
    if label.get("decision") != "selected":
        raise ValueError("unknown review decision")
    index, start, end = (label.get(k) for k in ("message", "start", "end"))
    if not all(type(v) is int and v >= 0 for v in (index, start, end)):
        raise ValueError("expected nonnegative message and character offsets")
    for entry in item["history"]:
        if entry["id"] == label.get("source") and index < len(entry["messages"]):
            body = entry["messages"][index]["text"]
            if (
                start < end <= len(body)
                and body[start:end] == label["quote"]
                and body[start:end].strip()
            ):
                return body[start:end]
    raise ValueError("selection is not present at the specified source offsets")


def export(lab: Path) -> None:
    """同一题的每种可见历史各出一份；标注者可以明确表示没有足够证据。"""
    packets = {}
    for repo, groups in COMMITS.items():
        src = lab / "sources" / repo
        for ref in " ".join(groups).split():
            case = json.loads((lab / "cases" / (repo + "-" + ref + ".json")).read_text("utf8"))
            rel, noise = history(src, case["revision"], case["query"])
            for turns in (rel, rel + noise):
                ordered = sorted(turns, key=lambda t: -t["order"])
                item = packet(
                    case, [enrich(src, t, lab / "historical-tests" / repo) for t in ordered]
                )
                packets[item["review_id"]] = item
    out = lab / "review-packets.jsonl"
    tmp = out.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as stream:
        for key in sorted(packets):
            stream.write(json.dumps(packets[key], ensure_ascii=False) + "\n")
    tmp.replace(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    export(parser.parse_args().lab.resolve())
