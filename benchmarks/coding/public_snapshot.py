"""Seal a dirty checkout's Python implementation for repeatable writer/reader comparisons."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def snapshot(root: Path, lab: Path) -> dict[str, str]:
    """Copy tracked and unignored source files; return a path keyed by relative names and bytes."""
    paths = (
        subprocess.check_output(
            ["git", "ls-files", "-co", "--exclude-standard", "-z", "--", "src"], cwd=root
        )
        .decode()
        .split("\0")
    )
    checksum = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=lab) as tmp:
        temp = Path(tmp)
        for name in sorted(set(paths) - {""}):
            src = root / name
            if not src.is_file():
                continue
            data = src.read_bytes()
            checksum.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
            dst = temp / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
        tag = checksum.hexdigest()
        dest = lab / "snapshots" / tag
        if not dest.exists():
            dest.parent.mkdir(exist_ok=True)
            shutil.copytree(temp, dest)
    return {"source_sha256": tag, "checkout": str(dest.resolve())}


def publish_accepted(lab: Path, data: dict[str, Any]) -> Path | None:
    """将通过门禁的策略按内容指纹写入实验的发布目录。"""
    if data["status"] != "released":
        return None
    from dmsa.gradient.replay_models import digest as policy_digest

    if policy_digest(data["policy"]) != data["version"]:
        raise ValueError("release policy hash mismatch")
    folder = lab / "releases"
    folder.mkdir(exist_ok=True)
    dst = folder / (data["version"] + ".json")
    payload = {k: data[k] for k in ("status", "policy", "version", "trials_hash")}
    if not dst.exists():
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False, encoding="utf8") as handle:
            json.dump(payload, handle, indent=2)
        Path(handle.name).replace(dst)
    elif json.loads(dst.read_text("utf8"))["policy"] != payload["policy"]:
        raise ValueError("different policy in content-addressed release")
    return dst


def main() -> None:
    """Capture a working implementation before changing it or before judging a candidate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument(
        "--name", choices=("baseline", "candidate-source", "final-reader"), required=True
    )
    args = parser.parse_args()
    lab = args.lab.resolve()
    lab.mkdir(parents=True, exist_ok=True)
    target = lab / (args.name + ".json")
    sealed = snapshot(Path(__file__).resolve().parents[2], lab)
    if target.exists():
        if json.loads(target.read_text("utf8")) != sealed:
            raise ValueError("snapshot already pinned to different source")
    else:
        with target.open("x", encoding="utf8") as stream:
            json.dump(sealed, stream, indent=2)


if __name__ == "__main__":
    main()
