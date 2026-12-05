"""用公开提交快照构造可审计的父版/子版回放仓库。"""

import argparse
import hashlib
import importlib.metadata
import io
import json
import os
import subprocess
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from benchmarks.coding.public_cases import candidate, verify
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError


def download(repo: str, ref: str) -> bytes:
    """按完整原始提交号下载快照，限制大小与等待时间。"""
    request = urllib.request.Request(
        f"https://codeload.github.com/pallets/{repo}/zip/{ref}",
        headers={"User-Agent": "dmsa-replay"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        data = response.read(30_000_001)
    if len(data) > 30_000_000:
        raise DMSAError("snapshot too large")
    return data


def unpack(data: bytes, root: Path) -> None:
    """只提取快照根下普通文件，不允许越界。"""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for item in archive.infolist():
            parts = PurePosixPath(item.filename).parts
            if len(parts) < 2 or item.is_dir():
                continue
            relative = PurePosixPath(*parts[1:])
            if ".." in relative.parts or ".git" in relative.parts or "\\" in str(relative):
                raise DMSAError("unsafe archive path")
            dest = root.joinpath(*relative.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(archive.read(item))


def git(root: Path, *args: str) -> str:
    """只在新建快照仓库执行本地 Git。"""
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "DMSA Replay",
        "GIT_AUTHOR_EMAIL": "replay@invalid",
        "GIT_COMMITTER_NAME": "DMSA Replay",
        "GIT_COMMITTER_EMAIL": "replay@invalid",
    }
    return (
        subprocess.check_output(["git", *args], cwd=root, env=env, stderr=subprocess.STDOUT)
        .decode()
        .strip()
    )


def create(root: Path, entry: dict) -> dict:
    """保留原始 SHA 和快照哈希，合成提交只用于本地 diff 与测试。"""
    root.mkdir(parents=True, exist_ok=False)
    parent = download(entry["repo"], entry["parents"][0])
    child = download(entry["repo"], entry["sha"])
    git(root, "init", "-q")
    unpack(parent, root)
    git(root, "add", "-f", "--all")
    git(root, "commit", "-q", "--allow-empty", "-m", "original parent snapshot")
    synthetic_parent = git(root, "rev-parse", "HEAD")
    git(root, "rm", "-q", "-r", "-f", "--ignore-unmatch", ".")
    unpack(child, root)
    git(root, "add", "-f", "--all")
    git(root, "commit", "-q", "--allow-empty", "-m", entry["subject"])
    synthetic_child = git(root, "rev-parse", "HEAD")
    return {
        "original_parent": entry["parents"][0],
        "original_child": entry["sha"],
        "parent_sha256": hashlib.sha256(parent).hexdigest(),
        "child_sha256": hashlib.sha256(child).hexdigest(),
        "synthetic_parent": synthetic_parent,
        "synthetic_child": synthetic_child,
    }


def run(lab: Path) -> None:
    """按预先筛出的测试文件顺序构造并预检，逐题记录全部结果。"""
    results = Path("benchmarks/results")
    screen = json.loads((results / "keyword-holdout-screen.json").read_bytes())
    selected = []
    for repo in ("flask", "werkzeug"):
        for kind in ("bug", "feature"):
            selected.extend(
                [
                    x
                    for x in screen["attempts"]
                    if x["repo"] == repo
                    and x["kind"] == kind
                    and x["status"] == "test_file_changed"
                ][:2]
            )
    selection = {
        "status": "partial: API rate limit; preflight may exclude cases",
        "items": selected,
    }
    selection_path = results / "keyword-holdout-snapshot-selection.json"
    if selection_path.exists() and json.loads(selection_path.read_bytes()) != selection:
        raise DMSAError("snapshot selection changed")
    write(selection_path, selection)
    report_path = results / "keyword-holdout-snapshot-preflight.json"
    report = json.loads(report_path.read_bytes()) if report_path.exists() else {"rows": []}
    done = {row["original_child"] for row in report["rows"]}
    for item in selected:
        if item["sha"] in done:
            continue
        root = lab / "snapshot-cases" / item["sha"] / item["repo"]
        mapping = create(root, item)
        case = candidate(root, mapping["synthetic_child"], item["kind"])
        check = verify(root, case)
        report["rows"].append({**mapping, "case": case, "preflight": check})
        write(report_path, report)


def retry(lab: Path) -> None:
    """保留旧的环境失败记录，单独写入补齐依赖后的预检。"""
    results = Path("benchmarks/results")
    old = json.loads((results / "keyword-holdout-snapshot-preflight.json").read_bytes())
    dependencies = {
        p: importlib.metadata.version(p) for p in ("Werkzeug", "itsdangerous", "blinker")
    }
    rows = []
    for item in old["rows"]:
        root = lab / "snapshot-cases" / item["original_child"] / item["case"]["repo"]
        rows.append({**item, "preflight": verify(root, item["case"])})
        write(
            results / "keyword-holdout-snapshot-preflight-deps.json",
            {"dependencies": dependencies, "rows": rows},
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retry-preflight", action="store_true")
    args = parser.parse_args()
    lab = Path("../.experiments/goal-independent").resolve()
    (retry if args.retry_preflight else run)(lab)
