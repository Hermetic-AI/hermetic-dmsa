"""只读复核预注册主结果，逐检索点统计核心答对且需证据却变空的情况。"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REGISTRATION = "ccf393f0db8e0185a210b8b828c72c33d2bfec9981eea7a9f60511a66d07cdd6"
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
    for k, p in by_key.items():
        row = raw[k]
        assert row["status_code"] == 200
        assert row["error"] is None
        assert isinstance(row["hits"], list)
        assert len(row["hits"]) == row["hit_count"] == p["hit_count"]
        assert p["verdict"] in {"pass", "fail", "empty_allowed"}
        enriched[k] = {**p, "empty": row["hits"] == [], "request_digest": row["request_digest"]}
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


def analyze(path: Path, smoke: bool) -> Json:
    """对两个独立版本各做两项配对比较。"""
    result = verified(path, smoke)
    comparisons = {}
    for version in ("old", "new"):
        ref = points(path, f"{version}_core_01_05", result)
        for arm in ("core_02", "core_03"):
            name = f"{version}_{arm}"
            comparisons[name] = count(ref, points(path, name, result))
    return {
        "official_score": None,
        "smoke": smoke,
        "registration_sha256": sha(HERE / "registration-b.json"),
        "results_sha256": sha(path / "results.json"),
        "comparisons": comparisons,
    }


def report(data: Json) -> str:
    """把四组变空计数单独列出，不改变主结果。"""
    label = "公开 V2 预演" if data["smoke"] else "B 轮独立新题"
    lines = [
        f"# {label} · 有必要证据的正确检索点变空",
        "",
        "各版以自身核心 01+05 为参照，分母仅含原本答对且需要证据的检索点。"
        "不要求整对答对。逐点明细见 [empty.json](empty.json)。",
        "",
        "| 候选 | 分母 | 变空 | 变空率 | 非空但改错 | 仍答对 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for arm, item in data["comparisons"].items():
        rate = f"{item['rate']:.2%}" if item["rate"] is not None else "未测"
        lines.append(
            f"| {arm} | {item['eligible']} | {item['became_empty']} | {rate} | "
            f"{item['wrong_nonempty']} | {item['still_correct']} |"
        )
    lines += [
        "",
        "空返回以接口实际返回的空数组为准，无法仅凭返回值判断是检索未命中还是内部过滤。"
        "同版对照的分母可与另一版不同，不能把跨版数量变化直接归因于某个模块。"
        "本地代理指标，official_score: null。",
        "",
        "各批正式题限回放一次，复算只读归档。A、B 题单不同，成绩不得直接相减。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """首次写入追加结果，后续只比对，不覆盖。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_dir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("禁止跳过校验")
    data = analyze(args.archive_dir.resolve(), args.smoke)
    files = {
        "empty.json": json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        "empty.md": report(data),
    }
    for name, contents in files.items():
        target = args.output / name
        if args.verify:
            assert contents == target.read_text("utf8")
        else:
            with target.open("x", encoding="utf8", newline="\n") as stream:
                stream.write(contents)


if __name__ == "__main__":
    main()
