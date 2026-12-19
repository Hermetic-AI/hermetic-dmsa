"""冻结提取协议，按请求缓存原始响应以便复核与续跑。"""

import hashlib
import json
from pathlib import Path

from benchmarks.comparison import incremental
from benchmarks.comparison.embedding import CHAT, digest
from benchmarks.comparison.semantic_revision import generate
from benchmarks.p61.data import OUT, cases, check, checksum
from benchmarks.p61.run import save
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError

ROOT = OUT.parent / "p61-p7-v1"


def guard(paths: list[Path], name: str) -> None:
    """防止混用不同模型或代码。"""
    meta = check()
    if meta["model"] != CHAT or digest(CHAT, 30) != meta["digest"]:
        raise ConsoleError("模型变化")
    manifest = {"base": meta, "files": {p.name: checksum(p) for p in paths}}
    ROOT.mkdir(exist_ok=True)
    dst = ROOT / (name + ".json")
    if dst.exists() and json.loads(dst.read_text("utf8")) != manifest:
        raise ConsoleError("版本变化")
    save(dst, manifest)


def cached(prompt: str, schema: Json) -> Json:
    """缓存只在同一冻结模型及相同请求内复用。"""
    key = hashlib.sha256(json.dumps([prompt, schema], sort_keys=True).encode()).hexdigest()
    path = ROOT / "cache" / (key + ".json")
    path.parent.mkdir(exist_ok=True)
    if path.exists():
        data: Json = json.loads(path.read_text("utf8"))
    else:
        try:
            data = {"result": generate(prompt, schema)}
        except ConsoleError as exc:
            data = {"failure": str(exc)}
        save(path, data)
    if "failure" in data:
        raise ConsoleError(data["failure"])
    result: Json = data["result"]
    return result


def main() -> None:
    """每段历史独立建索引。"""
    guard([Path(incremental.__file__), Path(__file__)], "build")
    folder = ROOT / "stories"
    folder.mkdir(exist_ok=True)
    for case in cases()[::3]:
        events = incremental.ingest(case["texts"], cached)
        save(folder / (case["story"] + ".json"), {"events": events})


if __name__ == "__main__":
    main()
