"""对两张仅数值不同的截图测量图文检索和按需回读。"""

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
from PIL import Image, ImageDraw, ImageFont

from benchmarks.coding.source_read_trials import write
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory


def screenshot(value: str) -> bytes:
    """绘制相同尺寸与版式的两个不同版本。"""
    image = Image.new("RGB", (480, 180), "white")
    draw = ImageDraw.Draw(image)
    font_path = Path("C:/Windows/Fonts/arial.ttf")
    font = (
        ImageFont.truetype(str(font_path), 36) if font_path.is_file() else ImageFont.load_default()
    )
    draw.text((25, 35), "TICKET", fill="black", font=font)
    draw.text((245, 35), value, fill="black", font=font)
    draw.text((25, 110), "STATUS READY", fill="black", font=font)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def part(data: bytes) -> dict:
    """转换成比赛 HTTP 接受的内联图片。"""
    return {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64," + base64.b64encode(data).decode()},
    }


def run(output: Path, *, injected: bool = False) -> None:
    """分别记录图文输入、返回版本、图像大小和可复现的原文摘要。"""
    images = {v: screenshot(v) for v in ("CODE41", "CODE87")}
    boxes = {}
    for value, data in images.items():
        boxes[hashlib.sha256(data).hexdigest()] = [
            [value, 245, 35, 160, 45],
            ["TICKET", 25, 35, 150, 45],
        ]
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
