"""汇总 datasets 目录体积并刷新 _manifest.json。"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

BASE = Path("F:/ds")
MANIFEST = BASE / "_manifest.json"


def walk_size(path: Path) -> tuple[int, int]:
    files = 0
    total = 0
    for root, _dirs, names in os.walk(path):
        if ".git" in Path(root).parts:
            continue
        for name in names:
            files += 1
            try:
                total += os.path.getsize(Path(root) / name)
            except OSError:
                pass
    return files, total


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    tot_hf = tot_gh = 0
    for group in ("hf", "github"):
        for d in sorted((BASE / group).iterdir()):
            if not d.is_dir():
                continue
            files, size = walk_size(d)
            if group == "hf":
                key = d.name.replace("__", "/")
                ok = files > 0
                tot_hf += size
            else:
                key = "gh:" + d.name.replace("__", "/", 1).removesuffix("_v2")
                ok = files > 0 and subprocess.run(
                    ["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True
                ).returncode == 0
                tot_gh += size
            manifest[key] = {
                "status": "ok" if ok else "failed",
                "path": str(d.resolve()),
                "bytes": size,
                "files": files,
            }
            print(f"{key:45s} {size / 1e9:6.2f} GB  files={files}  {'ok' if ok else 'FAIL'}")

    manifest["_meta"] = {
        "fetched_at": "2026-12-05",
        "hf_gb": round(tot_hf / 1e9, 2),
        "gh_gb": round(tot_gh / 1e9, 2),
    }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nHF {tot_hf / 1e9:.2f} GB + GitHub {tot_gh / 1e9:.2f} GB = {(tot_hf + tot_gh) / 1e9:.2f} GB")
    bad = [k for k, v in manifest.items() if isinstance(v, dict) and v.get("status") != "ok"]
    print("未完成:", bad or "无")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
