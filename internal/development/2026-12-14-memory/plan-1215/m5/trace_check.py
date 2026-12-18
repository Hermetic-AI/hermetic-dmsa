"""独立复查本批 Search 的来源分区、同侧原句、字符区间和上限。"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from m5_run import ARMS, content, sha, store


def inspect(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """同题左右侧独立建索引，按分区复建消息 ID，逐条核实返回原文。"""
    source: dict[tuple[str, str, str], tuple[str, str, str, str]] = {}
    stats: Counter[str] = Counter()
    failures = []
    for row in rows:
        req = row["request"]
        scope = req["user_id"] + ("#" + req["repo"] if req.get("repo") else "")
        pair = row["case_id"], row["side"]
        if row["op"] == "add":
            stats["adds"] += 1
            for i, msg in enumerate(req["messages"]):
                mid = hashlib.sha256(
                    "\0".join((scope, req["request_id"], str(i))).encode()
                ).hexdigest()
                key = (*pair, mid)
                assert key not in source
                source[key] = (scope, req["request_id"], req["session_id"], msg["content"])
            continue
        stats["searches"] += 1
        if len(row["hits"]) > req["top_k"]:
            stats["too_many"] += 1
        if not row["hits"]:
            stats["empty"] += 1
        for hit in row["hits"]:
            stats["hits"] += 1
            header, sep, body = hit["content"].partition("\n")
            match = re.search(
                r"\[request=(\S+) session=(\S+) message=(\w+) chars=(\d+):(\d+) ", header
            )
            issue = ""
            if not match or not sep:
                issue = "unparsed"
            else:
                rid, session, mid, start, end = match.groups()
                add = source.get((*pair, mid))
                if not add:
                    issue = "unknown"
                elif add[:3] != (scope, rid, session):
                    issue = "source_mismatch"
                elif (
                    not (0 <= int(start) < int(end) <= len(add[3]))
                    or body != add[3][int(start) : int(end)]
                ):
                    issue = "range_or_rewrite"
            if issue:
                stats[issue] += 1
                failures.append([*pair, row["probe_id"], issue])
            else:
                stats["verified"] += 1
    return {"counts": dict(stats), "exceptions": failures}


def audit(path: Path) -> dict[str, Any]:
    """要求归档与汇总摘要一致后再检查，判分结果不受影响。"""
    summary = content(path / "summary.json")
    assert summary["all_recomputed"]
    result = {}
    for key in ARMS:
        archive = path / f"{key}.json.gz"
        assert sha(archive) == summary["arms"][key]["archive_sha256"]
        with gzip.open(archive, "rt", encoding="utf8") as stream:
            result[key] = inspect(json.load(stream))
    return result


if __name__ == "__main__":
    store(Path(sys.argv[2]), audit(Path(sys.argv[1])))
