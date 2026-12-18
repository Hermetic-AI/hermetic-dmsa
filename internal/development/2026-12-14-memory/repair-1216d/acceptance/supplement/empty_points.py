"""只读复核预注册主结果，逐检索点统计核心答对且需证据却变空的情况。"""

from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REGISTRATION = "de63fcfb4e45de9b49e1c07947cdccd9c07f27275e5883d97669b8dcda45947d"
KEYS = ("case_id", "side", "probe_id")
Json = dict[str, Any]
Points = dict[tuple[str, ...], Json]


def read(path: Path) -> Json:
    """读取 JSON 文件。"""
    return dict(json.loads(path.read_bytes()))


def sha(path: Path) -> str:
    """核验原始字节。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def key(row: Json) -> tuple[str, ...]:
    """取出唯一检索点坐标。"""
    return tuple(row[field] for field in KEYS)


def verified(path: Path, smoke: bool) -> Json:
    """先从冻结的逐操作记录复算整卷和主统计，不启动 Add 或 Search。"""
    assert sha(HERE.parent / "registration.json") == REGISTRATION
    assert read(HERE / "registration-b.json") == {
        name: sha(HERE / name) for name in ("protocol-b.md", "empty_points.py")
    }
    path_to_manifest = path / "manifest.json"
    assert read(path_to_manifest)["smoke"] == smoke
    runner = HERE.parent / "accept.py"
    cmd = [sys.executable, "-B", str(runner), "verify", "--output", str(path)]
    subprocess.run(cmd, check=True)
    result = read(path / "results.json")
    assert result["all_recomputed"] is True
    assert result["smoke"] == smoke
    assert result["manifest_sha256"] == sha(path_to_manifest)
    assert all(c["comparable"] for c in result["comparisons"].values())
    return result


def points(path: Path, job: str, result: Json) -> Points:
    """把成功响应与判定一一匹配，按实际数组长度验证命中数。"""
    entry_path = path / f"{job}.json"
    assert sha(entry_path) == result["entry_sha256"][job]
    entry = read(entry_path)
    assert entry["metrics"]["run_incomplete"]["numerator"] == 0
    archive = path / f"{job}.json.gz"
    assert sha(archive) == result["arms"][job]["archive_sha256"]
    with gzip.open(archive, "rt", encoding="utf8") as stream:
        rows = [row for row in json.load(stream) if row["op"] == "search"]
    probes = [p for c in entry["cases"] for p in c["probes"]]
    raw = {key(row): row for row in rows}
    by_key = {key(p): p for p in probes}
    assert len(raw) == len(rows) == len(by_key) == len(probes)
    assert raw.keys() == by_key.keys()
    enriched: Points = {}
    arm = result["arms"][job]
    for (k, p), annotation, cited in zip(
        by_key.items(), arm["annotations"], arm["citations"], strict=True
    ):
        assert list(k) == annotation["key"]
        assert annotation["view"] == p["view"]
        assert annotation["limit"] == bool(p["limit_total"])
        row = raw[k]
        assert row["status_code"] == 200
        assert row["error"] is None
        assert isinstance(row["hits"], list)
        assert len(row["hits"]) == row["hit_count"] == p["hit_count"]
        assert p["verdict"] in {"pass", "fail", "empty_allowed"}
        enriched[k] = {
            **p,
            "annotation": annotation,
            "cited": cited,
            "empty": row["hits"] == [],
            "request_digest": row["request_digest"],
        }
    return enriched


def count(ref: Points, alt: Points) -> Json:
    """分母仅含原本答对且确需证据的检索点，不要求整对都对。"""
    assert ref.keys() == alt.keys()
    eligible = kept = wrong_nonempty = 0
    lost: list[Json] = []
    for k, original in ref.items():
        candidate = alt[k]
        assert original["request_digest"] == candidate["request_digest"]
        assert original["required_total"] == candidate["required_total"]
        if original["required_total"] <= 0 or original["verdict"] != "pass":
            continue
        assert not original["empty"]
        eligible += 1
        if candidate["empty"]:
            assert candidate["verdict"] == "fail"
            lost.append(dict(zip(KEYS, k, strict=True)))
        elif candidate["verdict"] == "pass":
            kept += 1
        else:
            assert candidate["verdict"] == "fail"
            wrong_nonempty += 1
    assert kept + wrong_nonempty + len(lost) == eligible
    return {
        "eligible": eligible,
        "became_empty": len(lost),
        "rate": len(lost) / eligible if eligible else None,
        "still_correct": kept,
        "wrong_nonempty": wrong_nonempty,
        "lost_points": lost,
    }
