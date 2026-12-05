"""可选 Windows OCR 子进程：stdin 图片，stdout 输出词框 JSON。"""

import asyncio
import importlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any


async def recognize(data: bytes) -> list[list[Any]]:
    """通过系统语言配置识别，不依赖调用方事件循环。"""
    storage = importlib.import_module("winrt.windows.storage")
    imaging = importlib.import_module("winrt.windows.graphics.imaging")
    ocr = importlib.import_module("winrt.windows.media.ocr")
    engine = ocr.OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        return []
    with tempfile.TemporaryDirectory() as td:
        path = Path(td, "input.img").resolve()
        path.write_bytes(data)
        file = await storage.StorageFile.get_file_from_path_async(str(path))
        stream = await file.open_async(storage.FileAccessMode.READ)
        decoder = await imaging.BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        result = await engine.recognize_async(bitmap)
        boxes: list[list[Any]] = []
        for line in result.lines:
            for word in line.words:
                rect = word.bounding_rect
                if word.text and len(word.text) <= 256:
                    boxes.append(
                        [word.text, int(rect.x), int(rect.y), int(rect.width), int(rect.height)]
                    )
                if len(boxes) >= 512:
                    return boxes
        return boxes


def main() -> None:
    """输入过大或子进程出错交由父进程安全回退。"""
    data = sys.stdin.buffer.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        sys.exit(1)
    sys.stdout.write(json.dumps(asyncio.run(recognize(data)), ensure_ascii=True))


if __name__ == "__main__":
    main()
