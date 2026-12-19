"""冻结输入及模型原始回答，单次抽取不传预期和授权。"""

import argparse
import hashlib
import json
from dataclasses import asdict
from http.client import HTTPConnection
from pathlib import Path
from time import perf_counter

from dmsa.memory import CodingMemoryError
from dmsa.memory.adapters.scope_frame import instruction

from .cases import SOURCES, cases

OPTIONS = {"num_ctx": 2048, "num_predict": 128, "temperature": 0, "seed": 42}
MODEL = "qwen3:4b"
VOCAB = {
    d: sorted({w for row in rows.splitlines() for w in row.split()[4::3]})
    for d, rows in SOURCES.items()
}


def infer(prompt: str, text: str, port: int) -> dict[str, object]:
    """只访问回环地址，不透传代理。"""
    body = {
        "model": MODEL,
        "stream": False,
        "think": False,
        "format": {"type": "array", "items": {"type": "string"}, "maxItems": 36},
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}],
        "options": OPTIONS,
    }
    conn = HTTPConnection("127.0.0.1", port, timeout=180)
    start = perf_counter()
    try:
        conn.request(
            "POST", "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        response = conn.getresponse()
        if response.status != 200:
            raise CodingMemoryError("model unavailable")
        reply = json.loads(response.read())
        return {
            "raw": reply["message"]["content"],
            "reason": reply["done_reason"],
            "tokens": reply["eval_count"],
            "seconds": round(perf_counter() - start, 3),
        }
    finally:
        conn.close()


def main() -> None:
    """保留断点并校验数据、提示、词表和模型配置。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--split", choices=("dev", "hold"), required=True)
    args = parser.parse_args()
    root = args.out
    root.mkdir(exist_ok=True, parents=True)
    rows = cases()
    config = [
        MODEL,
        OPTIONS,
        {d: instruction(v) for d, v in VOCAB.items()},
        [asdict(r) for r in rows],
    ]
    raw = json.dumps(config, sort_keys=True, ensure_ascii=False).encode()
    manifest = root / "inputs.json"
    if not manifest.exists():
        manifest.write_bytes(raw)
    if manifest.read_bytes() != raw:
        raise CodingMemoryError("dataset or prompt drift")
    path = root / (args.split + ".jsonl")
    done = (
        {json.loads(r)["key"] for r in path.read_bytes().splitlines()} if path.exists() else set()
    )
    with path.open("ab") as stream:
        for c in rows:
            if c.split != args.split or c.key in done:
                continue
            result = infer(instruction(VOCAB[c.domain]), c.text, args.port)
            record = {"key": c.key, "sha": hashlib.sha256(raw).hexdigest(), **result}
            stream.write(json.dumps(record, ensure_ascii=False).encode() + b"\n")
            stream.flush()


if __name__ == "__main__":
    main()
