"""补齐被中断的 git 工作区（含 git-lfs 文件），不依赖 git-lfs 二进制。

思路：`git clone` 中断或仓库使用 LFS 时，工作区会缺文件而对象库完好。
本脚本按 HEAD 树逐个补齐，LFS 内容直接走 media.githubusercontent.com。

用法：
    python scripts/rehydrate_repo.py datasets/github/AQ-MedAI__MedMemoryBench
    python scripts/rehydrate_repo.py datasets/github/harveyai__harvey-labs --threads 8
"""

from __future__ import annotations

import argparse
import subprocess
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "").strip()[-300:])
    return proc.stdout


def _origin(repo: Path) -> tuple[str, str]:
    url = _git(repo, "remote", "get-url", "origin").strip()
    slug = url.split("github.com")[-1].strip("/:").removesuffix(".git")
    owner, name = slug.split("/", 1)
    return owner, name


def _fetch(url: str, dest: Path) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["curl", "-sS", "-L", "--retry", "2", "--connect-timeout", "25", "-o", str(dest), url],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return f"ERR {(proc.stderr or '').strip()[-120:]}"
    if dest.stat().st_size < 200 and b"git-lfs.github.com" in dest.read_bytes()[:60]:
        return "ERR lfs-pointer"
    return "ok"


def main() -> int:
    parser = argparse.ArgumentParser(description="按 HEAD 树补齐仓库工作区")
    parser.add_argument("repo", type=Path)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--ref", default="HEAD")
    args = parser.parse_args()

    repo: Path = args.repo.resolve()
    owner, name = _origin(repo)
    paths = [p for p in _git(repo, "ls-tree", "-r", "--name-only", "-z", args.ref).split("\0") if p]

    todo = [p for p in paths if not (repo / p).exists() or (repo / p).stat().st_size == 0]
    print(f"{owner}/{name}: 树内 {len(paths)} 个文件，待补 {len(todo)} 个")

    errors: list[str] = []
    ok = 0
    with ThreadPoolExecutor(max_workers=args.threads) as pool:
        jobs = {
            pool.submit(
                _fetch,
                f"https://media.githubusercontent.com/media/{owner}/{name}/{args.ref}/"
                f"{urllib.parse.quote(p, safe='/')}",
                repo / p,
            ): p
            for p in todo
        }
        for fut in as_completed(jobs):
            path = jobs[fut]
            try:
                result = fut.result()
            except Exception as exc:  # 单文件失败不影响整体
                result = f"ERR {type(exc).__name__}"
            if result == "ok":
                ok += 1
            else:
                errors.append(f"{path}: {result}")

    print(f"补齐成功 {ok}/{len(todo)}，失败 {len(errors)}")
    for line in errors[:8]:
        print("  ", line)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
