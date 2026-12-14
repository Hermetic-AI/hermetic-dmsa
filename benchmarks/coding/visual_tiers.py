"""多模态三档对照的合成夹具、OCR 置信度降级标注与字段正确率分档.

纯确定性：PIL 渲染合成截图（同版式、字段值不同），按真值字段核对 OCR 词表
产出降级标注；不调用模型、不依赖 winrt（真词框由 ``windows_ocr_baseline``
识别后传入）。夹具扩到 4 值 × 2 渲染质量，取代此前的两张图。
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

VALUES = ("CODE41", "CODE87", "CODE53", "CODE96")
RENDERS = ("clean", "degraded")
CLEAN_FONT = 36
DEGRADED_FONT = 20
STATIC_FIELDS = ("TICKET", "STATUS", "READY")


def _font(size: int) -> ImageFont.ImageFont:
    """加载 Arial，缺失时用默认字体（跨平台可复现）."""
    path = Path("C:/Windows/Fonts/arial.ttf")
    if path.is_file():
        return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def render(value: str, *, degraded: bool = False) -> tuple[bytes, list[list]]:
    """渲染一张合成截图并返回真值词框 ``[text, x, y, w, h]``.

    ``degraded`` 用小字号加降采样模糊模拟低质量扫描，诱发真实 OCR 误读。
    """
    size = DEGRADED_FONT if degraded else CLEAN_FONT
    image = Image.new("RGB", (480, 180), "white")
    draw = ImageDraw.Draw(image)
    font = _font(size)
    boxes: list[list] = []
    for text, x, y, w, h in (
        ("TICKET", 25, 35, 150, 45),
        (value, 245, 35, 160, 45),
        ("STATUS", 25, 110, 150, 45),
        ("READY", 225, 110, 150, 45),
    ):
        draw.text((x, y), text, fill="black", font=font)
        boxes.append([text, x, y, w, h])
    if degraded:
        image = image.resize((image.width // 2, image.height // 2)).resize(
            (image.width, image.height)
        )
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue(), boxes


def fixtures() -> dict[str, dict[str, Any]]:
    """4 值 × 2 质量的截图夹具；键为 ``<value>_<render>``."""
    result: dict[str, dict[str, Any]] = {}
    for value in VALUES:
        for render_name in RENDERS:
            png, boxes = render(value, degraded=render_name == "degraded")
            result[f"{value}_{render_name}"] = {
                "value": value,
                "render": render_name,
                "png": png,
                "boxes": boxes,
            }
    return result


def expected_fields(value: str) -> list[str]:
    """该截图的真值字段列表."""
    return [value, *STATIC_FIELDS]


def annotate(expected: list[str], words: list[list]) -> dict[str, Any]:
    """按真值字段核对 OCR 词表，产出置信度降级标注.

    Windows OCR 无置信度分数，这里以「真值字段是否被识别」为降级代理：
    任一字段缺失即 ``ocr_degraded``，缺失字段逐个列出，供下游回退裁剪/原图档。
    """
    found = {str(word[0]) for word in words}
    missing = [field for field in expected if field not in found]
    return {
        "fields_expected": list(expected),
        "fields_missing": missing,
        "fields_found": len(expected) - len(missing),
        "ocr_degraded": bool(missing),
    }


def field_accuracy(annotations: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """字段正确率分档：按渲染质量档汇总字段恢复率与降级图数."""
    tiers: dict[str, Any] = {}
    for key, entry in annotations.items():
        render_name = key.rsplit("_", 1)[-1]
        tier = tiers.setdefault(
            render_name,
            {"images": 0, "degraded_images": 0, "fields_expected": 0, "fields_found": 0},
        )
        tier["images"] += 1
        tier["degraded_images"] += int(bool(entry.get("ocr_degraded")))
        tier["fields_expected"] += len(entry.get("fields_expected", []))
        tier["fields_found"] += int(entry.get("fields_found", 0))
    for tier in tiers.values():
        denominator = tier["fields_expected"]
        tier["field_accuracy"] = (
            round(tier["fields_found"] / denominator, 4) if denominator else None
        )
    return tiers
