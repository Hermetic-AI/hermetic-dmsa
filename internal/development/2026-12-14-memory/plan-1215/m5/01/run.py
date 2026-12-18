"""用独立进程执行 M4 开工与最终源码的往返，输出可复核证据。"""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from typing import Any

HERE = Path(__file__).resolve().parent
NEW = HERE.parents[5]
OLD = Path(gettempdir()) / "dmsa-m4-review-r4ls0uyp"
STAGES = {
    "seed": OLD,
    "upgrade": NEW,
    "restart": NEW,
    "downgrade": OLD,
    "again": NEW,
    "old_clear": OLD,
    "after_old_clear": NEW,
    "post_main": NEW,
    "post_branch": NEW,
}


def digest(root: Path) -> str:
    """只核对产品源码，不读取测试或题库。"""
    manifest = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (root / "src").rglob("*.py")
    }
    data = "".join(f"{manifest[p]}  {p}\n" for p in sorted(manifest))
    return hashlib.sha256(data.encode()).hexdigest()


def branch(root: Path) -> None:
    """在新版重启后分叉，防止旧版清除实验污染普通回退链。"""
    paths = list(root.glob("*.db"))
    assert len(paths) == 8
    for source in paths:
        a = sqlite3.connect(source)
        b = sqlite3.connect(root / ("branch-" + source.name))
        try:
            a.backup(b)
        finally:
            b.close()
            a.close()


def main() -> None:
    """校验冻结的产品散列，临时运行，收集所有失败而不吞掉错误。"""
    hashes = {"old": digest(OLD), "new": digest(NEW)}
    assert hashes == {
        "old": "7d62fdeedfe88396d42f9210f1d2f441da8c393b8b57f124902583380ded6b3b",
        "new": "975ced550df7a18c621ccb47b75453df553f4b2ddfe236acefc5ff2f11b5bda4",
    }
    results: list[dict[str, Any]] = []
    failed = []
    total = 0
    with TemporaryDirectory(prefix="m5-01-") as folder:
        tmp = Path(folder)
        (tmp / ".sandbox").touch()
        for stage, source in STAGES.items():
            env = dict(
                os.environ,
                PYTHONPATH=str((source / "src").resolve()),
                PYTHONHASHSEED="0",
                PYTHONUTF8="1",
                PYTHONDONTWRITEBYTECODE="1",
                TEMP=folder,
                TMP=folder,
            )
            subprocess.run(
                [sys.executable, "-B", str(HERE / "probe.py"), stage],
                env=env,
                cwd=tmp,
                check=True,
                timeout=120,
            )
            data = json.loads((tmp / (stage + ".json")).read_text(encoding="utf8"))
            assert data["src"] == env["PYTHONPATH"]
            assert len(data["arms"]) == 8
            results.append(data)
            for arm, record in data["arms"].items():
                for check in record["checks"]:
                    total += 1
                    if not check["ok"]:
                        failed.append(dict(stage=stage, arm=arm, **check))
            if stage == "restart":
                branch(tmp)
    assert hashes == {"old": digest(OLD), "new": digest(NEW)}
    output = {
        "product_sha256": hashes,
        "official_score": None,
        "checks": total,
        "passed": total - len(failed),
        "failed": len(failed),
        "failures": failed,
        "runs": results,
    }
    (HERE / "results.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8"
    )
    sys.stdout.write(f"{total} checks, {len(failed)} failed\n")
    sys.exit(int(bool(failed)))


if __name__ == "__main__":
    main()
