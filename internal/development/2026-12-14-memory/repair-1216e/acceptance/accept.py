"""在校验过的 06 快照中运行独立验收或只读复算。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
ARCHIVE = ROOT / "benchmarks/results/repair-1216c/product.zip"
ARCHIVE_SHA = "84e7c1153a8eb2cfbdcaf0fbff6f40f3498bbb3246ceef3e6e4eb708bc7189fb"
OLD_SHA = "81e694069696abc9806d7c789eb592f0e8b88207700c985b3227aa6575146507"
V2 = Path("benchmarks/memory_api/eval06_delivery/v2")
REGISTRATION = HERE / "registration.json"
APPROVAL = HERE / "approval.json"
SWITCHES = ("scope_revision", "recheck", "evidence_sets", "source_span", "support_state")
CORE = "core_01_05"
ARMS = {
    "baseline": "00000",
    CORE: "10001",
    "core_02": "11001",
    "core_03": "10101",
    "core_04": "10011",
    "full": "11111",
}
JOBS = {f"{label}_{arm}": label for arm in ARMS for label in ("old", "new")}
Json = dict[str, Any]


def read(path: Path) -> Json:
    """读取单个 JSON 对象。"""
    return dict(json.loads(path.read_bytes()))


def write(path: Path, data: Json) -> None:
    """新建输出，禁止意外覆盖。"""
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def sha(path: Path) -> str:
    """计算文件原始字节摘要，不转换换行。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def policy(job: str) -> dict[str, int]:
    """以注册顺序生成五项开关的目标值。"""
    return {s: int(v) for s, v in zip(SWITCHES, ARMS[job.split("_", 1)[1]], strict=True)}


def registered() -> Json:
    """绑定协议与本目录全部运行脚本。"""
    return {p.name: sha(p) for p in [HERE / "protocol.md", *sorted(HERE.glob("*.py"))]}


def validate(root: Path, digest: str) -> dict[str, str]:
    """验证快照摘要、文件全集与每个文件的内容。"""
    assert sha(root / "snapshot.json") == digest
    files = read(root / "snapshot.json")
    names = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    assert names == {*files, "snapshot.json"}, names ^ {*files, "snapshot.json"}
    for name, value in files.items():
        assert (root / name).resolve().is_relative_to(root), name
        assert sha(root / name) == value, name
    return {name: value for name, value in files.items() if name.startswith("benchmarks/")}


def original(root: Path) -> dict[str, str]:
    """只解包已登记的 C 轮 版本，作为两版共同的裁判。"""
    assert sha(ARCHIVE) == ARCHIVE_SHA
    with ZipFile(ARCHIVE) as archive:
        snapshot = archive.read("snapshot.json")
        assert hashlib.sha256(snapshot).hexdigest() == OLD_SHA
        names = [*json.loads(snapshot), "snapshot.json"]
        assert sorted(archive.namelist()) == sorted(names)
        for name in names:
            target = root / name
            assert target.resolve().is_relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(archive.read(name))
    return validate(root, OLD_SHA)


def inputs(smoke: bool, old: Path) -> list[Path]:
    """只在批准后读取正式输入，预演路径固定为公开 V2。"""
    if smoke:
        return [old / V2 / f"dev_{kind}.jsonl" for kind in ("cases", "gold")]
    return [HERE.parent / "fresh" / f"{kind}.jsonl" for kind in ("cases", "gold")]


def signatures() -> Json:
    """绑定 E 批双方签署、盲审封存和标注约定，拒绝跨批次替换。"""
    files = ("fresh/author.json", "audit/auditor.json", "audit/independent_seal.json", "rubric.md")
    paths = [HERE.parent / item for item in files]
    author, auditor = map(read, paths[:2])
    assert author["signer"] != auditor["signer"]
    assert author["role"] == "author"
    assert auditor["role"] == "auditor"
    assert author["batch"] == auditor["batch"] == "E"
    assert author["status"] == auditor["status"] == "signed"
    assert auditor["differences"] == []
    assert auditor["checks"]["pairs_passed"] == 120
    assert sha(paths[0]) == auditor["author_sha256"]
    assert sha(paths[2]) == auditor["seal_sha256"]
    assert sha(paths[3]) == author["rubric_sha256"] == auditor["rubric_sha256"]
    for path in inputs(False, HERE):
        key = path.stem + "_sha256"
        assert sha(path) == author[key] == auditor[key]
    return {name: sha(path) for name, path in zip(files, paths, strict=True)}


def contract(smoke: bool, old: Path) -> Json:
    """以独立记录约束题目、答案、旧产品、新产品和执行程序。"""
    assert read(REGISTRATION) == registered()
    for letter in ("b", "d"):
        folder = HERE / "supplement"
        registration = folder / f"registration-{letter}.json"
        checks = read(registration)
        assert all(sha(folder / name) == h for name, h in checks.items())
    if smoke:
        hashes = [sha(p) for p in inputs(True, old)]
        new, approval = OLD_SHA, None
    else:
        signed = read(APPROVAL)
        assert signed["approved"] is True
        assert signed["registration"] == sha(REGISTRATION)
        assert signed["official_score"] is None
        assert signed["dual_signed"] is True
        assert signed["supplement_registration"] == sha(HERE / "supplement/registration-b.json")
        assert signed["extra_registration"] == sha(HERE / "supplement/registration-d.json")
        assert signed["signatures"] == signatures()
        hashes = signed["inputs"]
        new, approval = signed["new_snapshot"], sha(APPROVAL)
        assert new != OLD_SHA
        assert hashes == [sha(p) for p in inputs(False, old)]
    return {
        "smoke": smoke,
        "inputs": hashes,
        "sources": {"old": OLD_SHA, "new": new},
        "archive": ARCHIVE_SHA,
        "arms": ARMS,
        "registration": sha(REGISTRATION),
        "supplement_registration": sha(HERE / "supplement/registration-b.json"),
        "extra_registration": sha(HERE / "supplement/registration-d.json"),
        "approval": approval,
        "workers": 4,
        "hashseed": 0,
        "official_score": None,
    }


def child(root: Path, output: Path, job: str) -> None:
    """子进程只加载指定版本，禁用模型并清空继承的产品设置。"""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DMSA_")}
    env.update(
        PYTHONPATH=os.pathsep.join([str(root), str(root / "src")]),
        PYTHONHASHSEED="0",
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        DMSA_RSI_MODELS="false",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
    )
    cmd = [sys.executable, "-B", str(HERE / "recount.py"), str(output), job]
    subprocess.run(cmd, env=env, cwd=root, check=True)


def execute(action: str, output: Path, repaired: Path | None) -> None:
    """分离一次正式重放和任意次只读复核，保存执行环境。"""
    verify = action == "verify"
    scratch = HERE / "work"
    os.environ.update(TMP=str(scratch), TEMP=str(scratch), TMPDIR=str(scratch))
    assert output.is_relative_to(HERE)
    scratch.mkdir(exist_ok=True)
    if action == "fresh":
        assert output == HERE / "formal"
    with TemporaryDirectory(prefix="accept-06-", dir=scratch) as tmp:
        old = Path(tmp).resolve() / "verified"
        evaluation = original(old)
        path = output / "manifest.json"
        smoke = read(path)["smoke"] if verify else action == "smoke"
        spec = contract(smoke, old)
        if not verify:
            new = old if smoke else repaired
            assert new is not None
            assert validate(new, spec["sources"]["new"]) == evaluation
            output.mkdir(parents=True, exist_ok=False)
            packages = ["pmd", "fastapi", "httpx", "pydantic", "starlette"]
            info = {
                **spec,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "python": sys.version,
                "packages": {p: version(p) for p in packages},
                "evaluation": evaluation,
            }
            write(path, info)
            frozen = sha(path)
            roots = {"old": old, "new": new}
            with ThreadPoolExecutor(max_workers=spec["workers"]) as pool:
                list(pool.map(lambda name: child(roots[JOBS[name]], output, name), JOBS))
            assert sha(path) == frozen
            assert validate(new, spec["sources"]["new"]) == evaluation
        child(old, output, "verify" if verify else "summarize")
        assert validate(old, OLD_SHA) == evaluation
        assert spec == contract(smoke, old)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["register", "smoke", "fresh", "verify"])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--new", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("禁止跳过校验")
    if args.action == "register":
        write(REGISTRATION, registered())
    else:
        if not args.output or (args.action == "fresh") != bool(args.new):
            parser.error("请指定 --output，仅 fresh 指定 --new")
        execute(args.action, args.output.resolve(), args.new.resolve() if args.new else None)
