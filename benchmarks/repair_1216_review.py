"""只读复算已见 M5 六组，区分题对得失、应答返空与相对核心新增的误删。"""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from benchmarks.memory_api.compare import verdicts_from_records
from benchmarks.memory_api.spec import load_cases, load_gold, match_gold

ROOT = Path(__file__).resolve().parents[1]
M5 = ROOT / "internal/development/2026-12-14-memory/plan-1215/m5"
STORE = ROOT / "benchmarks/results"
ARMS = ("baseline", "core_01_05", "core_02", "core_03", "core_04", "full")
CORE = ARMS[1]
Json = dict[str, Any]
Index = dict[str, Json]


def digest(data: bytes) -> str:
    """返回原始字节的摘要。"""
    return hashlib.sha256(data).hexdigest()


def checked(archive: ZipFile, name: str, original: Json) -> Index:
    """使用已登记题单、原策略与逐操作记录重建判定，拒绝缺记录、换开关和改写结果。"""
    cases = load_cases(M5 / "new/cases.jsonl")
    gold = load_gold(M5 / "new/gold.jsonl")
    match_gold(cases, gold)
    raw = archive.read(name + ".json.gz")
    result = json.loads(archive.read(name + ".json"))
    assert digest(raw) == result["archive_sha256"]
    assert result["features"] == original["features"]
    assert result["official_score"] is None
    records = json.loads(gzip.decompress(raw))
    assert len(records) == original["operations"] == 1500
    verdicts = verdicts_from_records(
        cases, gold, records, expected_policy=original["features"], expected_run=result["run_id"]
    )
    assert not any(v.integrity for v in verdicts)
    assert [v.to_dict() for v in verdicts] == result["cases"]
    index = {v.case_id: v.to_dict() for v in verdicts}
    assert len(index) == 240
    return index


def probes(rows: Index) -> Index:
    """按题、侧和搜索编号对齐每个检索点。"""
    return {
        "/".join([key, p["side"], p["probe_id"]]): p
        for key, case in rows.items()
        for p in case["probes"]
    }


def delta(before: Index, after: Index) -> Json:
    """逐题核算胜负，逐点查出原先正确却返回空的必要问题。"""
    assert before.keys() == after.keys()
    won = [k for k in before if not before[k]["passed"] and after[k]["passed"]]
    lost = [k for k in before if before[k]["passed"] and not after[k]["passed"]]
    old, new = probes(before), probes(after)
    assert old.keys() == new.keys()
    empty = [
        k
        for k, p in new.items()
        if p["required_total"] and not p["hit_count"] and old[k]["verdict"] == "pass"
    ]
    return {
        "won": won,
        "lost": lost,
        "correct_to_empty": empty,
        "reference_correct_required": sum(
            bool(p["required_total"]) and p["verdict"] == "pass" for p in old.values()
        ),
    }


def summary(rows: Index, families: dict[str, str]) -> Json:
    """不把可以留空的检索点算成漏答。"""
    points = list(probes(rows).values())
    needed = [p for p in points if p["required_total"]]
    assert len(points) == 560
    assert len(needed) == 500
    return {
        "passed": sum(x["passed"] for x in rows.values()),
        "by_family": {
            f: sum(case["passed"] for k, case in rows.items() if families[k] == f)
            for f in sorted(set(families.values()))
        },
        "required_empty": sum(not p["hit_count"] for p in needed),
        "required_complete": sum(not p["missing_groups"] for p in needed),
        "foreign": sum(bool(p["foreign_leaks"]) for p in points),
        "scoped": sum(bool(p["scope_violations"]) for p in points),
        "stale": sum(bool(p["stale_leaks"]) for p in points),
        "failed": [key for key, x in rows.items() if not x["passed"]],
    }


def review(folder: Path) -> Json:
    """验证新旧产品与相同评分材料，再按冻结判定核对归档。"""
    reference = json.loads((M5 / "results.json").read_bytes())
    families = {c.case_id: c.family for c in load_cases(M5 / "new/cases.jsonl")}
    with ZipFile(folder / "product.zip") as source:
        raw = source.read("snapshot.json")
        snapshot = json.loads(raw)
        assert all(digest(source.read(k)) == v for k, v in snapshot.items())
        assert all(
            digest((ROOT / k).read_bytes()) == v
            for k, v in snapshot.items()
            if not k.startswith("src/")
        )
    result: Json = {"official_score": None, "snapshot": digest(raw), "arms": {}}
    with ZipFile(STORE / "m5-1216/replay.zip") as first, ZipFile(folder / "old.zip") as second:
        meta = json.loads(second.read("manifest.json"))
        assert meta["sources"][1] == result["snapshot"]
        assert (
            meta["inputs"]
            == reference["inputs"]
            == [digest((M5 / "new" / (p + ".jsonl")).read_bytes()) for p in ("cases", "gold")]
        )
        assert meta["runner"] == digest((M5 / "m5_run.py").read_bytes())
        public = json.loads(second.read("public.json"))
        assert len(public) == len({(r["suite"], r["arm"]) for r in public}) == 24
        result["public"] = public
        new = {}
        previous = {}
        for name in ARMS:
            original = reference["arms"][name]
            assert digest(first.read(name + ".json.gz")) == original["archive_sha256"]
            old = checked(first, name, original)
            previous[name] = old
            new[name] = checked(second, name, original)
            before = summary(old, families)
            assert before["passed"] == original["passed"]
            result["arms"][name] = {
                "before": before,
                "after": summary(new[name], families),
                "vs_previous": delta(old, new[name]),
            }
        for name in ARMS[2:]:
            result["arms"][name]["vs_core"] = delta(new[CORE], new[name])
            result["arms"][name]["previous_vs_core"] = delta(previous[CORE], previous[name])
    return result


def check_seen(folder: Path, batch: str = "a") -> None:
    """逐条复算先前见过的题，严禁并入本版独立题。"""
    path = folder / f"seen-{batch}.zip"
    summary_data = json.loads(path.with_suffix(".json").read_bytes())
    material = M5.parent.parent / {"a": "repair-1216", "b": "repair-1216b"}[batch]
    prior = json.loads((material / "acceptance/results.json").read_bytes())
    assert digest(path.read_bytes()) == summary_data["archive_sha256"]
    assert (
        prior["inputs"]
        == summary_data["inputs"]
        == [digest((material / "fresh" / (p + ".jsonl")).read_bytes()) for p in ("cases", "gold")]
    )
    with ZipFile(folder / "product.zip") as archive:
        assert digest(archive.read("snapshot.json")) == summary_data["snapshot"]
    cases = load_cases(material / "fresh/cases.jsonl")
    gold = load_gold(material / "fresh/gold.jsonl")
    match_gold(cases, gold)
    with ZipFile(path) as archive:
        for arm in ARMS:
            data = summary_data["arms"][arm]
            before = prior["arms"]["new_" + arm]
            rows = json.loads(archive.read(arm + "/records.json"))
            doc = json.loads(archive.read(arm + "/results.json"))
            verdicts = verdicts_from_records(
                cases,
                gold,
                rows,
                expected_policy=before["features"],
                expected_run=rows[0]["run_id"],
            )
            assert [v.to_dict() for v in verdicts] == doc["cases"]
            assert not any(v.integrity for v in verdicts)
            lost = {v.case_id for v in verdicts if not v.passed}
            assert sorted(lost - set(before["failures"])) == data[f"versus_{batch}_lost"]
            assert sorted(set(before["failures"]) - lost) == data[f"versus_{batch}_won"]
            assert len(cases) - len(lost) == data["passed"]
            points = [p for case in doc["cases"] for p in case["probes"]]
            history = [p for p in points if p["view"] == "historical"]
            assert len(history) == 40
            assert sum(p["verdict"] == "pass" for p in history) == data["history_correct"]
            assert (
                sum(not p["hit_count"] for p in points if p["required_total"])
                == data["required_empty"]
            )


if __name__ == "__main__":
    if not __debug__:
        sys.exit("复算必须启用断言")
    if sys.argv[1:] not in ([], ["--followup"], ["--final"]):
        sys.exit("使用 --followup 核对 B 版，--final 核对 C 版")
    folder = STORE / (
        "repair-1216" + {"": "", "--followup": "b", "--final": "c"}["".join(sys.argv[1:])]
    )
    if sys.argv[1:]:
        check_seen(folder)
    if sys.argv[1:] == ["--final"]:
        check_seen(folder, "b")
    report = review(folder)
    assert report == json.loads((folder / "regression.json").read_bytes())
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
