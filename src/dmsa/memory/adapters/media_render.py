"""图文事件的回读渲染：按 OCR 词框决定返回原图还是带边距的裁图。"""

from __future__ import annotations

import base64
import io
import json
import re
import sqlite3
from typing import Any

from dmsa.memory.coding.models import SearchHit


def _ocr_mentioned(text: str, query: str) -> bool:
    """ASCII 词只匹配完整标识，中文词仍可贴邻中文查询。"""
    word = text.strip().casefold()
    if not word:
        return False
    folded = query.casefold()
    if word.isascii() and any(c.isalnum() or c == "_" for c in word):
        return bool(re.search(r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", folded))
    return word in folded


def render_event(
    db: sqlite3.Connection, scope: str, hit: SearchHit, query: str
) -> list[dict[str, Any]]:
    """只为首个命中事件返回一张图，词框唯一命中时返回带边距的裁图。"""
    from PIL import Image

    rows = db.execute(
        "SELECT p.text,p.digest,a.mime,a.boxes FROM media_parts p "
        "LEFT JOIN media_assets a USING(user_id,digest) WHERE p.user_id=? "
        "AND p.mid=COALESCE((SELECT message_id FROM chunks WHERE user_id=? AND id=?),?) "
        "ORDER BY p.ordinal",
        (scope, scope, hit.id, hit.id),
    ).fetchall()
    if not rows:
        return []
    output: list[dict[str, Any]] = []
    chosen = next(
        (
            r[1]
            for r in rows
            if r[1] and any(_ocr_mentioned(str(b[0]), query) for b in json.loads(r[3]))
        ),
        next((r[1] for r in rows if r[1]), ""),
    )
    has_image = False
    for text, digest, mime, raw in rows:
        if not digest:
            if text:
                output.append({"type": "text", "text": text[:800]})
        elif digest == chosen and not has_image:
            data = db.execute(
                "SELECT bytes FROM media_assets WHERE user_id=? AND digest=?", (scope, digest)
            ).fetchone()[0]
            boxes = [b for b in json.loads(raw) if _ocr_mentioned(str(b[0]), query)]
            if len(boxes) == 1 and not re.search(r"layout|整体|布局|relative", query, re.I):
                _, x, y, w, h = boxes[0]
                with Image.open(io.BytesIO(data)) as im:
                    box = (
                        max(0, x - w),
                        max(0, y - h),
                        min(im.width, x + 2 * w),
                        min(im.height, y + 2 * h),
                    )
                    buf = io.BytesIO()
                    if im.getexif().get(274, 1) == 1 and box[0] < box[2] and box[1] < box[3]:
                        im.crop(box).convert("RGB").save(buf, format="PNG")
                    if 0 < len(buf.getvalue()) < len(data):
                        data, mime = buf.getvalue(), "image/png"
            uri = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
            output.append({"type": "image_url", "image_url": {"url": uri}})
            has_image = True
    return output
