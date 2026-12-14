"""用 Windows OCR 的真实词框回放多张相似截图，按渲染档统计字段正确率。"""

import argparse
import asyncio
import base64
import hashlib
import io
import json
import shutil
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from winrt.windows.graphics.imaging import BitmapDecoder
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage import FileAccessMode, StorageFile

from benchmarks.coding.source_read_trials import write
from benchmarks.coding.visual_baseline import part
from benchmarks.coding.visual_tiers import (
    annotate,
    expected_fields,
    field_accuracy,
    fixtures,
)
from dmsa.errors import DMSAError
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory


async def recognize(images: dict[str, bytes]) -> tuple[dict, str]:
    """调用本机 OCR；保存原词和实际像素位置。"""
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise DMSAError("Windows OCR language unavailable")
    found = {}
    with tempfile.TemporaryDirectory() as td:
        for name, data in images.items():
            path = Path(td, name + ".png").resolve()
            path.write_bytes(data)
            file = await StorageFile.get_file_from_path_async(str(path))
            stream = await file.open_async(FileAccessMode.READ)
            decoder = await BitmapDecoder.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            response = await engine.recognize_async(bitmap)
            words = []
            for line in response.lines:
                for word in line.words:
                    box = word.bounding_rect
                    words.append(
                        [word.text, int(box.x), int(box.y), int(box.width), int(box.height)]
                    )
            found[name] = words
    return found, str(engine.recognizer_language.language_tag)


def run(output: Path, *, production: bool = False) -> None:
    """核对真实词框、裁图像素与响应字节，按渲染档标注字段降级，可选走生产回退。"""
    if production and (sys.platform != "win32" or shutil.which("tesseract")):
        raise DMSAError("production Windows fallback requires Windows without Tesseract")
    kit = fixtures()
    images = {key: item["png"] for key, item in kit.items()}
    words, language = asyncio.run(recognize(images))
    indexed = {hashlib.sha256(images[k]).hexdigest(): v for k, v in words.items()}
    annotations = {
        key: annotate(expected_fields(item["value"]), words[key])
        for key, item in kit.items()
    }
    rows = []
    add_ms = []
    with tempfile.TemporaryDirectory() as td:
        memory = CodingMemory(Path(td) / "memory.db")
        try:
            override = (
                nullcontext()
                if production
                else patch(
                    "dmsa.memory.coding.write_service.ocr_boxes",
                    side_effect=lambda a: indexed[a.digest],
                )
            )
            with (
                override,
                TestClient(create_app(memory, "key"), headers={"X-Api-Key": "key"}) as http,
            ):
                scope = {"user_id": "u", "repo": "visual-real-ocr"}
                for i, data in enumerate(images.values()):
                    started = perf_counter()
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
                    add_ms.append((perf_counter() - started) * 1000)
                for key, item in kit.items():
                    value, original = item["value"], item["png"]
                    for mode, query in (
                        ("ocr_crop", "What is the number " + value + "?"),
                        ("ocr_full", "What is the layout of number " + value + "?"),
                        ("image_exact", [part(original)]),
                    ):
                        resp = http.post("/search", json={**scope, "query": query, "top_k": 5})
                        resp.raise_for_status()
                        hits = resp.json()["data"]
                        content = hits[0]["content"] if hits else []
                        parts = content if isinstance(content, list) else []
                        uri = next(
                            (p["image_url"]["url"] for p in parts if p.get("type") == "image_url"),
                            "",
                        )
                        returned = base64.b64decode(uri.partition(",")[2]) if uri else b""
                        crop_ok = False
                        matches = [b for b in words[key] if b[0] == value]
                        if returned and len(matches) == 1:
                            _, x, y, w, h = matches[0]
                            im = Image.open(io.BytesIO(original)).convert("RGB")
                            box = (
                                max(0, x - w),
                                max(0, y - h),
                                min(im.width, x + 2 * w),
                                min(im.height, y + 2 * h),
                            )
                            crop_ok = (
                                Image.open(io.BytesIO(returned)).convert("RGB").tobytes()
                                == im.crop(box).tobytes()
                            )
                        rows.append(
                            {
                                "value": value,
                                "render": item["render"],
                                "mode": mode,
                                "hit_count": len(hits),
                                "ocr_degraded": annotations[key]["ocr_degraded"],
                                "fields_missing": annotations[key]["fields_missing"],
                                "ocr_value_found": len(matches) == 1,
                                "exact_original": returned == original,
                                "exact_detected_crop": crop_ok,
                                "image_bytes": len(returned),
                                "response_bytes": len(
                                    json.dumps(hits, ensure_ascii=False).encode("utf8")
                                ),
                                "source_id": hits[0]["id"] if hits else "",
                            }
                        )
        finally:
            memory.close()
    write(
        output,
        {
            "official_score": None,
            "metric_scope": "本地代理指标：无官方成绩，official_score 为 null",
            "ocr": "production OCR fallback"
            if production
            else "Windows OCR injected for experiment",
            "production_ocr_changed": production,
            "language": language,
            "add_ms": add_ms,
            "boxes": words,
            "ocr_annotations": annotations,
            "field_accuracy_by_tier": field_accuracy(annotations),
            "images": {
                k: {
                    "sha256": hashlib.sha256(v).hexdigest(),
                    "bytes": len(v),
                    "value": kit[k]["value"],
                    "render": kit[k]["render"],
                }
                for k, v in images.items()
            },
            "rows": rows,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output",
        type=Path,
        nargs="?",
        default=Path("benchmarks/results/visual-windows-ocr-tiers.json"),
    )
    parser.add_argument("--production", action="store_true")
    options = parser.parse_args()
    run(options.output.resolve(), production=options.production)
