"""按分层清单拉取 Agent Memory 评测数据集。

用法：
    python scripts/fetch_datasets.py --list
    python scripts/fetch_datasets.py --only hf --tier core
    python scripts/fetch_datasets.py --only gh
    python scripts/fetch_datasets.py --only hf --tier extended

约定：
- 数据落在 `datasets/`，HF 数据集放 `hf/<org>__<name>`，GitHub 仓库放 `github/<owner>__<repo>`。
- 每个条目结果写入 `datasets/_manifest.json`，失败不中断后续条目。
- 通过环境变量 HF_ENDPOINT 走镜像；默认 https://hf-mirror.com。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 数据根可用 DMSA_DATA_DIR 覆盖：Windows 下 260 字符路径上限会拦住深层数据集的检查，
# 本机把数据放在短路径 F:\ds，再用目录联接 datasets\ -> F:\ds 保持仓库入口不变。
DATA = Path(os.environ["DMSA_DATA_DIR"]) if os.environ.get("DMSA_DATA_DIR") else ROOT / "datasets"
MANIFEST = DATA / "_manifest.json"
HF_ENDPOINT = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com").rstrip("/")

# (repo_id, 体积GB, 分层, 忽略模式)
HF_ITEMS: list[tuple[str, float, str, list[str]]] = [
    # core：文本基线 + 代码记忆 + 多模态对话 + 中文
    ("xiaowu0162/longmemeval-cleaned", 3.03, "core", []),
    ("ai-hyz/MemoryAgentBench", 0.08, "core", []),
    ("Mohammadta/BEAM", 0.11, "core", []),
    ("Mohammadta/BEAM-10M", 0.34, "core", []),
    ("bowen-upenn/PersonaMem-v1", 0.25, "core", []),
    ("Ethan-Bei/Mem-Gallery", 0.55, "core", [".DS_Store", "**/.DS_Store"]),
    ("Tongyi-ConvAI/VibeMemBench", 2.32, "core", []),
    ("justis-xu/memory-eval-zh", 0.49, "core", []),
    ("princeton-nlp/SWE-bench", 0.12, "core", []),
    ("princeton-nlp/SWE-bench_Verified", 0.01, "core", []),
    ("SWE-bench/SWE-bench_Multimodal", 0.01, "core", []),
    ("THUDM/LongBench-v2", 0.47, "core", []),
    # extended：大体积但仍有整体价值
    ("bowen-upenn/PersonaMem-v2", 4.58, "extended", []),
    ("bowen-upenn/PersonaMem-v3", 1.95, "extended", []),
    ("xiyuRenBill/MEMLENS", 3.89, "extended", []),
    ("xinrongzhang2022/InfiniteBench", 2.50, "extended", []),
    # partial：只取标注/元数据，不取音视频本体
    ("RoboMemArenaBenchmark/RoboMemArena", 0.78, "partial", ["Multi-*/**"]),
    ("AudioMemory/voxmembench", 0.01, "partial", ["data/**"]),
    ("booydar/babilong", 0.70, "partial", ["data/128k*/**", "data/256k*/**", "data/512k*/**", "data/1m*/**"]),
]

GH_ITEMS: list[tuple[str, str]] = [
    # (owner/repo, 分层)
    ("snap-research/locomo", "core"),
    ("xiaowu0162/LongMemEval", "core"),
    ("HUST-AI-HYZ/MemoryAgentBench", "core"),
    ("mohammadtavakoli78/BEAM", "core"),
    ("wangzhiran2015/Memora", "core"),
    ("AQ-MedAI/MedMemoryBench", "core"),
    ("import-myself/Membench", "core"),
    ("jiayuanz3/SWEContextBench", "core"),
    ("harveyai/harvey-labs", "core"),
    ("Yanjun-Zhao/Mem-Gallery", "core"),
    ("mem0ai/memory-benchmarks", "core"),
    ("MemTensor/OmniMemEval", "core"),
    ("BaiL-Lab/MemEngine", "core"),
    ("AML-memory/agent-memory-leaderboard", "core"),
    ("TeleAI-UAGI/Awesome-Agent-Memory", "core"),
    ("xrenaf/MEMLENS", "extended"),
    ("swagshaw/voxmem", "extended"),
    ("OpenHelix-Team/RoboMemArena", "extended"),
]


def _fmt(gb: float) -> str:
    return f"{gb * 1024:.0f} MB" if gb < 1 else f"{gb:.2f} GB"


def _load_manifest() -> dict:
    if MANIFEST.exists():
        try:
            return json.loads(MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _save_manifest(data: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _glob_match(path: str, patterns: list[str]) -> bool:
    """支持 `**` 的简易 glob 匹配（用于排除大目录）。"""
    for pat in patterns:
        rx = pat.replace(".", r"\.").replace("**", "\x00").replace("*", "[^/]*").replace("\x00", ".*")
        if re.fullmatch(rx, path):
            return True
    return False


def _hf_files(repo_id: str) -> list[tuple[str, int]]:
    """列出 HF 数据集文件与体积。"""
    url = f"{HF_ENDPOINT}/api/datasets/{repo_id}?blobs=true"
    with urllib.request.urlopen(url, timeout=60) as resp:
        data = json.load(resp)
    return [(s["rfilename"], s.get("size", 0) or 0) for s in data.get("siblings", [])]


def _download(url: str, dest: Path, expect: int) -> str:
    """单文件直下，已完整则跳过；中断可用 -C - 续传，截断则整文件重写。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and expect and dest.stat().st_size == expect:
        return "skip"

    def _curl(resume: bool) -> int:
        cmd = ["curl", "-sS", "-L", "--retry", "3", "--retry-delay", "2", "--connect-timeout", "25"]
        if resume:
            cmd.append("-C")
            cmd.append("-")
        cmd += ["-o", str(dest), url]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        return proc.returncode

    rc = _curl(resume=True)
    got = dest.stat().st_size if dest.exists() else 0
    if expect and got != expect:
        # 续传被服务端忽略或连接早断：整文件重写一次（覆盖不产生删除）
        rc = _curl(resume=False)
        got = dest.stat().st_size if dest.exists() else 0
    if rc not in (0, 33):  # 33 = 服务端不支持续传
        raise RuntimeError(f"curl exit {rc}")
    if expect and got != expect:
        raise RuntimeError(f"size mismatch {got} != {expect}")
    return "ok"


def pull_hf(repo_id: str, ignore: list[str], record: dict) -> None:
    """通过镜像直下数据集文件；不产生临时文件，避免删除保护拦截。"""
    target = DATA / "hf" / repo_id.replace("/", "__")
    started = time.time()
    try:
        files = [(p, s) for p, s in _hf_files(repo_id) if p != ".gitattributes" and not _glob_match(p, ignore)]
        errors: list[str] = []
        done = 0
        with ThreadPoolExecutor(max_workers=16) as pool:
            futures = {
                pool.submit(
                    _download,
                    f"{HF_ENDPOINT}/datasets/{repo_id}/resolve/main/{urllib.parse.quote(p, safe='/')}",
                    target / p,
                    size,
                ): p
                for p, size in files
            }
            for fut in as_completed(futures):
                path = futures[fut]
                try:
                    fut.result()
                    done += 1
                except Exception as exc:
                    errors.append(f"{path}: {exc}")
        status = "ok" if not errors else ("partial" if done else "failed")
        record[repo_id] = {
            "status": status,
            "path": str(target),
            "bytes": _dir_size(target),
            "files": f"{done}/{len(files)}",
            "errors": errors[:5],
            "seconds": round(time.time() - started, 1),
            "ignore": ignore,
        }
    except Exception as exc:  # 单条失败不影响整体
        record[repo_id] = {
            "status": "failed",
            "path": str(target),
            "error": f"{type(exc).__name__}: {exc}",
            "seconds": round(time.time() - started, 1),
        }


def pull_gh(repo: str, record: dict) -> None:
    """浅克隆 GitHub 仓库；大文件走 LFS 时不拉二进制。"""
    target = DATA / "github" / repo.replace("/", "__")
    started = time.time()
    if (target / ".git").exists():
        record[f"gh:{repo}"] = {"status": "skipped", "path": str(target), "reason": "already cloned"}
        return
    env = dict(os.environ)
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["git", "clone", "--depth", "1", "--filter=blob:none", f"https://github.com/{repo}.git", str(target)]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800)
    if proc.returncode != 0:
        # 首次失败会留下半个目录，必须清掉才能重试
        if target.exists() and not (target / ".git").exists():
            shutil.rmtree(target, ignore_errors=True)
        cmd = ["git", "clone", "--depth", "1", f"https://github.com/{repo}.git", str(target)]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800)
    if proc.returncode == 0:
        record[f"gh:{repo}"] = {
            "status": "ok",
            "path": str(target),
            "bytes": _dir_size(target),
            "seconds": round(time.time() - started, 1),
        }
    else:
        record[f"gh:{repo}"] = {
            "status": "failed",
            "path": str(target),
            "error": (proc.stderr or "").strip().splitlines()[-1:] or ["git clone failed"],
            "seconds": round(time.time() - started, 1),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="分层拉取 agent memory 评测数据集")
    parser.add_argument("--only", choices=["hf", "gh", "all"], default="all")
    parser.add_argument("--tier", choices=["core", "extended", "partial", "all"], default="all")
    parser.add_argument("--list", action="store_true", help="只打印清单与体积")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    hf = [i for i in HF_ITEMS if args.tier in ("all", i[2])]
    gh = [i for i in GH_ITEMS if args.tier in ("all", i[1])]

    if args.list:
        print("== HF ==")
        for rid, gb, tier, _ in hf:
            print(f"  [{tier:8s}] {rid:42s} {_fmt(gb):>9s}")
        print(f"  合计 {_fmt(sum(i[1] for i in hf))}")
        print("== GitHub ==")
        for repo, tier in gh:
            print(f"  [{tier:8s}] {repo}")
        return 0

    DATA.mkdir(parents=True, exist_ok=True)
    record = _load_manifest()
    record.setdefault("_meta", {})

    if args.only in ("hf", "all"):
        for rid, gb, tier, ignore in hf:
            print(f"[hf/{tier}] {rid} (~{_fmt(gb)})", flush=True)
            if args.dry_run:
                continue
            pull_hf(rid, ignore, record)
            _save_manifest(record)
            print(f"          -> {record[rid]['status']}", flush=True)

    if args.only in ("gh", "all"):
        if shutil.which("git") is None:
            print("git 不可用，跳过 GitHub 部分", file=sys.stderr)
        else:
            for repo, tier in gh:
                print(f"[gh/{tier}] {repo}", flush=True)
                if args.dry_run:
                    continue
                try:
                    pull_gh(repo, record)
                except Exception:
                    record[f"gh:{repo}"] = {"status": "failed", "error": traceback.format_exc(limit=1)}
                _save_manifest(record)
                print(f"          -> {record[f'gh:{repo}']['status']}", flush=True)

    ok = sum(1 for k, v in record.items() if isinstance(v, dict) and v.get("status") == "ok")
    bad = [k for k, v in record.items() if isinstance(v, dict) and v.get("status") == "failed"]
    print(f"\n完成：{ok} 个成功，{len(bad)} 个失败")
    for k in bad:
        print(f"  失败 {k}: {record[k].get('error')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
