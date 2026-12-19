"""显式准备横评的固定版 Qwen3 ONNX 文件，不传出任何评测数据。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from benchmarks.comparison.embedding import ROOT, TOKENIZER, WEIGHTS
from dmsa.errors import ConsoleError

REVISION = "c25a394dd583836952667c12f008335071b3f43d"
URL = "https://huggingface.co/onnx-community/Qwen3-Embedding-0.6B-ONNX/resolve/"


def _verify(path: Path, expected: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ConsoleError("模型文件校验失败。已有文件不会被覆盖。")


def main() -> None:
    """按 SHA-256 校验两个文件，已正确安装时完全离线。"""
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, expected in (("tokenizer.json", TOKENIZER), ("onnx/model_int8.onnx", WEIGHTS)):
        path = ROOT / Path(name).name
        if path.exists():
            _verify(path, expected)
            continue
        with TemporaryDirectory(dir=ROOT) as folder:
            temporary = Path(folder) / path.name
            with httpx.stream(
                "GET", URL + REVISION + "/" + name, follow_redirects=True, timeout=120
            ) as res:
                res.raise_for_status()
                with temporary.open("xb") as out:
                    for block in res.iter_bytes():
                        out.write(block)
            _verify(temporary, expected)
            if not path.exists():
                temporary.rename(path)


if __name__ == "__main__":
    main()
