"""对多张仅字段值不同的合成截图测量图文检索和按需回读（4 值夹具）."""

import argparse
import base64
import hashlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from benchmarks.coding.source_read_trials import write
from benchmarks.coding.visual_tiers import fixtures
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory


def part(data: bytes) -> dict:
    """转换成比赛 HTTP 接受的内联图片。"""
    return {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64," + base64.b64encode(data).decode()},
    }


def run(output: Path, *, injected: bool = False) -> None:
    """分别记录图文输入、返回版本、图像大小和可复现的原文摘要。"""
    clean = [item for item in fixtures().values() if item["render"] == "clean"]
    images = {item["value"]: item["png"] for item in clean}
    boxes = {
        hashlib.sha256(item["png"]).hexdigest(): item["boxes"] for item in clean
    }
    overrides = (
        patch(
            "dmsa.memory.coding.write_service.ocr_boxes",
            side_effect=lambda asset: boxes[asset.digest],
        )
        if injected
        else None
    )
    with tempfile.TemporaryDirectory() as tmp:
        memory = CodingMemory(Path(tmp) / "memory.db")
        try:
            if overrides:
                overrides.start()
            with TestClient(create_app(memory, "key"), headers={"X-Api-Key": "key"}) as http:
                scope = {"user_id": "u", "repo": "visual"}
                for i, data in enumerate(images.values()):
                    resp = http.post(
                        "/add",
                        json={
                            **scope,
                            "request_id": str(i),
                            "session_id": "s",
                            "messages": [{"role": "user", "content": [part(data)]}],
                        },
                    )
                    resp.raise_for_status()
                rows = []
                for value, data in images.items():
                    for mode, query in (
                        ("ocr_crop", "What is the number " + value + "?"),
                        ("ocr_full", "What is the layout of number " + value + "?"),
                        ("image_exact", [part(data)]),
                    ):
                        resp = http.post("/search", json={**scope, "query": query, "top_k": 5})
                        resp.raise_for_status()
                        hits = resp.json()["data"]
                        raw = json.dumps(hits, ensure_ascii=False).encode("utf8")
                        content = hits[0]["content"] if hits else []
                        parts = content if isinstance(content, list) else []
                        uri = next(
                            (p["image_url"]["url"] for p in parts if p.get("type") == "image_url"),
                            "",
                        )
                        returned = base64.b64decode(uri.partition(",")[2]) if uri else b""
                        size = list(Image.open(io.BytesIO(returned)).size) if returned else []
                        expected_crop = Image.open(io.BytesIO(data)).crop((85, 0, 480, 125))
                        same_crop = bool(returned) and (
                            Image.open(io.BytesIO(returned)).convert("RGB").tobytes()
                            == expected_crop.convert("RGB").tobytes()
                        )
                        rows.append(
                            {
                                "value": value,
                                "mode": mode,
                                "response_bytes": len(raw),
                                "image_bytes": len(returned),
                                "image_size": size,
                                "exact_original": returned == data,
                                "exact_crop": same_crop,
                                "returned_sha256": hashlib.sha256(returned).hexdigest()
                                if returned
                                else "",
                                "source_id": hits[0]["id"] if hits else "",
                                "hit_count": len(hits),
                            }
                        )
        finally:
            if overrides:
                overrides.stop()
            memory.close()
    write(
        output,
        {
            "official_score": None,
            "metric_scope": "本地代理指标：无官方成绩，official_score 为 null",
            "ocr": "injected_ground_truth_boxes"
            if injected
            else "tesseract"
            if shutil.which("tesseract")
            else "windows_optional_attempted"
            if sys.platform == "win32" and importlib.util.find_spec("winrt")
            else "unavailable",
            "images": {
                k: {"sha256": hashlib.sha256(v).hexdigest(), "bytes": len(v)}
                for k, v in images.items()
            },
            "rows": rows,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--injected", action="store_true")
    args = parser.parse_args()
    run(args.output, injected=args.injected)
