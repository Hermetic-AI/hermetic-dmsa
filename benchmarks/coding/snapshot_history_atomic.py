"""从真实上游第一父链快照还原有出处的源码差异历史。"""

import difflib
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path, PurePosixPath

from benchmarks.coding.github_snapshot_cases import download
from benchmarks.coding.public_history import EXCLUDE, pack_diff
from benchmarks.coding.public_replay import digest
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError

RESULTS = Path("benchmarks/results")


def python_sources(data: bytes) -> dict[str, str]:
    """只读取归档中的业务 Python 文件，不落地或执行。"""
    result = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            parts = PurePosixPath(entry.filename).parts
            if len(parts) < 2 or entry.is_dir():
                continue
            rel = PurePosixPath(*parts[1:])
            if (
                ".." in rel.parts
                or "\\" in str(rel)
                or rel.suffix != ".py"
                or rel.parts[0] in ("test", "tests", "docs", "scripts")
                or entry.file_size > 1_000_000
            ):
                continue
            try:
                result[rel.as_posix()] = archive.read(entry).decode("utf8")
            except UnicodeError:
                continue
    return result


def snapshot(cache: Path, ref: str) -> tuple[dict[str, str], str]:
    """保存并哈希快照；读取缓存时仍核对归档可解析。"""
    path = cache / (ref + ".zip")
    if not path.exists():
        path.write_bytes(download("flask", ref))
    data = path.read_bytes()
    return python_sources(data), hashlib.sha256(data).hexdigest()


def diff(before: dict[str, str], after: dict[str, str]) -> str:
    """每个文件使用精确原行生成差异，再执行已有字符上限。"""
    sections = []
    for path in sorted(before.keys() | after.keys()):
        a, b = before.get(path, ""), after.get(path, "")
        if a == b:
            continue
        body = "".join(
            difflib.unified_diff(
                a.splitlines(True),
                b.splitlines(True),
                fromfile="a/" + path,
                tofile="b/" + path,
                n=2,
            )
        )
        sections.append(f"diff --git a/{path} b/{path}\n" + body)
    return pack_diff("".join(sections), 1800)


def run(lab: Path) -> None:
    """先冻结原始祖先链，再获取快照及生成历史。"""
    base = json.loads((RESULTS / "snapshot-blank-baseline.plan.json").read_bytes())
    listing = json.loads((RESULTS / "keyword-holdout-commit-list.json").read_bytes())["flask"]
    lookup = {x["sha"]: x for x in listing}
    cases = []
    for item in base["inputs"]:
        current = item["original_parent"]
        chain = []
        for _ in range(40):
            entry = lookup.get(current)
            if not entry or not entry["parents"]:
                break
            chain.append(entry)
            current = entry["parents"][0]
        cases.append(
            {
                "original_child": item["original_child"],
                "query": item["case"]["query"],
                "chain": chain,
            }
        )
    frozen = {
        "baseline": digest(base),
        "depth": 40,
        "cases": cases,
        "selection": "first-parent changes; no target commit; title-word proxy",
    }
    frozen_path = RESULTS / "snapshot-history-atomic.plan.json"
    if frozen_path.exists() and json.loads(frozen_path.read_bytes()) != frozen:
        raise DMSAError("history plan changed")
    write(frozen_path, frozen)
    cache = lab / "snapshot-history"
    cache.mkdir(parents=True, exist_ok=True)
    hashes = {}
    histories = []
    for case in cases:
        words = set(re.findall(r"\w{3,}", case["query"].lower())) - {
            "fix",
            "add",
            "the",
            "for",
            "and",
            "with",
            "issue",
        }
        turns = []
        for order, entry in enumerate(case["chain"]):
            if len(entry["parents"]) != 1 or EXCLUDE.search(entry["subject"]):
                continue
            child, hashes[entry["sha"]] = snapshot(cache, entry["sha"])
            parent, hashes[entry["parents"][0]] = snapshot(cache, entry["parents"][0])
            body = diff(parent, child)
            if not body:
                continue
            overlap = len(words & set(re.findall(r"\w{3,}", entry["subject"].lower())))
            turns.append(
                {
                    "order": order,
                    "request_id": entry["sha"],
                    "session_id": entry["sha"],
                    "messages": [
                        {"role": "user", "content": entry["subject"]},
                        {"role": "assistant", "content": body},
                    ],
                    "proxy": overlap,
                }
            )
        histories.append({"original_child": case["original_child"], "turns": turns})
    write(
        RESULTS / "snapshot-history-atomic.json",
        {"plan": digest(frozen), "snapshots": hashes, "histories": histories},
    )


if __name__ == "__main__":
    run(Path("../.experiments/goal-independent").resolve())
