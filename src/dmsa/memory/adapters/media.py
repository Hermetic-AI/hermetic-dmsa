"""图文事件的内容指纹、局部保真视图和受作用域约束的图像召回。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import importlib.util
import io
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from typing import Any

from dmsa.memory.coding.models import CodingMemoryValidationError, SearchHit

MIB = 1024 * 1024
DETAIL = re.compile(
    r"colou?r|number|serial|digit|label|layout|image|photo|picture|颜色|数字|编号|布局|图片|照片|小字",
    re.I,
)


@dataclass(frozen=True)
class ImagePart:
    """经过解码校验的来源资产与轻量视觉指纹。"""

    ordinal: int
    mime: str
    digest: str
    bits: str
    data: bytes


def decode_image(uri: str, ordinal: int) -> ImagePart:
    """只解码内联 JPEG/PNG/WebP，先约束字节与像素再计算颜色和轮廓指纹。"""
    from PIL import Image, ImageStat, UnidentifiedImageError

    header, _, encoded = uri.partition(",")
    if (
        header not in {f"data:image/{kind};base64" for kind in ("png", "jpeg", "webp")}
        or len(encoded) > (10 * MIB + 2) // 3 * 4
    ):
        raise CodingMemoryValidationError("unsupported or oversized inline image")
    try:
        data = base64.b64decode(encoded, validate=True)
        if len(data) > 10 * MIB:
            raise ValueError("oversized")
        with Image.open(io.BytesIO(data)) as im:
            mime = Image.MIME.get(im.format or "", "")
            if mime != header[5:-7] or im.width * im.height > 24_000_000:
                raise ValueError("unexpected image dimensions or format")
            rgb = im.convert("RGB")
            gray = rgb.resize((9, 8)).convert("L").tobytes()
            edges = sum(
                int(gray[y * 9 + x] > gray[y * 9 + x + 1]) << (8 * y + x)
                for y in range(8)
                for x in range(8)
            )
            color = bytes(round(c) for c in ImageStat.Stat(rgb.resize((1, 1))).mean).hex()
        return ImagePart(
            ordinal, mime, hashlib.sha256(data).hexdigest(), f"{edges:016x}{color}", data
        )
    except (
        ValueError,
        binascii.Error,
        OSError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
    ) as exc:
        raise CodingMemoryValidationError("invalid image") from exc


def ocr_boxes(asset: ImagePart) -> list[list[Any]]:
    """优先 Tesseract；Windows 可选本机 OCR，失败回退原图。"""
    binary = shutil.which("tesseract")
    if not binary:
        return _windows_ocr_boxes(asset)
    try:
        proc = subprocess.run(
            [binary, "stdin", "stdout", "tsv"],
            input=asset.data,
            capture_output=True,
            timeout=3,
            check=True,
        )
        boxes = []
        for line in proc.stdout.decode("utf8", errors="replace").splitlines()[1:]:
            cols = line.split("\t", 11)
            if len(cols) == 12 and cols[-1].strip() and float(cols[10]) >= 75:
                boxes.append([cols[-1], *(int(v) for v in cols[6:10])])
        return boxes[:512]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _windows_ocr_boxes(asset: ImagePart) -> list[list[Any]]:
    """在隔离子进程运行可选系统 OCR，严格限制时间与结果形状。"""
    if sys.platform != "win32":
        return []
    try:
        if importlib.util.find_spec("winrt") is None:
            return []
        proc = subprocess.run(
            [sys.executable, "-m", "dmsa.memory.adapters.windows_ocr"],
            input=asset.data,
            capture_output=True,
            timeout=3,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if len(proc.stdout) > 1_000_000:
            return []
        data = json.loads(proc.stdout)
        if not isinstance(data, list) or len(data) > 512:
            return []
        for row in data:
            if (
                not isinstance(row, list)
                or len(row) != 5
                or not isinstance(row[0], str)
                or not 0 < len(row[0]) <= 256
                or any(type(n) is not int or not 0 <= n <= 24_000_000 for n in row[1:])
                or not row[3]
                or not row[4]
            ):
                return []
        return data
    except (OSError, ValueError, ImportError, subprocess.SubprocessError):
        return []


def bands(bits: str) -> tuple[str, ...]:
    """分段轮廓指纹和量化颜色限定视觉候选池。"""
    return (
        *tuple(f"{n}:{bits[n : n + 4]}" for n in range(0, 16, 4)),
        "rgb:" + "".join(bits[n] for n in (16, 18, 20)),
    )


def store_event(
    db: sqlite3.Connection,
    scope: str,
    mid: str,
    parts: tuple[str | ImagePart, ...],
    prepared: dict[str, list[list[Any]]],
) -> None:
    """按内容哈希复用字节，按消息及顺序独立保留来源。"""
    for i, part in enumerate(parts):
        if isinstance(part, str):
            db.execute("INSERT INTO media_parts VALUES(?,?,?,?,?)", (scope, mid, i, part, ""))
        else:
            db.execute(
                "INSERT OR IGNORE INTO media_assets VALUES(?,?,?,?,?,?)",
                (
                    scope,
                    part.digest,
                    part.mime,
                    part.bits,
                    part.data,
                    json.dumps(prepared.get(part.digest, [])),
                ),
            )
            keys = [("image", term) for term in bands(part.bits)]
            keys.extend(("ocr", str(box[0]).casefold()) for box in prepared.get(part.digest, []))
            db.executemany(
                "INSERT OR IGNORE INTO media_keys VALUES(?,?,?,?)",
                ((scope, kind, term, part.digest) for kind, term in keys),
            )
            db.execute(
                "INSERT INTO media_parts VALUES(?,?,?,?,?)", (scope, mid, i, "", part.digest)
            )


def visual_hits(
    db: sqlite3.Connection, scope: str, images: tuple[ImagePart, ...], k: int, revision: int | None
) -> list[SearchHit]:
    """以轮廓汉明距离及平均色差在可见图像中找近邻；拒绝远邻。"""
    best: dict[str, float] = {}
    for image in images:
        keys = bands(image.bits)
        for mid, digest, bits in db.execute(
            "SELECT p.mid,a.digest,a.bits FROM media_parts p JOIN media_assets a "
            "ON p.user_id=a.user_id AND p.digest=a.digest JOIN messages m ON m.id=p.mid "
            "JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id "
            "WHERE p.user_id=? AND r.revision<=? AND p.digest IN (SELECT digest FROM media_keys "
            "WHERE user_id=? AND kind='image' AND term IN (?,?,?,?,?) UNION SELECT ?) "
            "ORDER BY (p.digest=?) DESC,r.revision DESC,p.mid LIMIT 240",
            (
                scope,
                revision if revision is not None else 2**63 - 1,
                scope,
                *keys,
                image.digest,
                image.digest,
            ),
        ):
            dist = (int(bits[:16], 16) ^ int(image.bits[:16], 16)).bit_count() / 64
            color = (
                sum(
                    abs(a - b)
                    for a, b in zip(
                        bytes.fromhex(bits[16:]), bytes.fromhex(image.bits[16:]), strict=False
                    )
                )
                / 765
            )
            score = 1.0 if digest == image.digest else 1.0 - (dist + color) / 2
            if score >= 0.85:
                best[mid] = max(best.get(mid, 0), score)
    return [
        SearchHit(mid, f"[image source={mid}]", best[mid])
        for mid in sorted(best, key=lambda m: (-best[m], m))[:k]
    ]


def ocr_hits(
    db: sqlite3.Connection, scope: str, query: str, revision: int | None, k: int
) -> list[SearchHit]:
    """直接从 OCR 词项召回没有配套图注的历史事件。"""
    words = sorted(set(re.findall(r"[\w-]{2,}", query.casefold())))[:32]
    if not words:
        return []
    slots = ",".join("?" for _ in words)
    rows = db.execute(
        "SELECT p.mid,count(DISTINCT a.term) AS n FROM media_keys a JOIN media_parts p "
        "ON a.user_id=p.user_id AND a.digest=p.digest JOIN messages m ON m.id=p.mid "
        "JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id "
        f"WHERE a.user_id=? AND a.kind='ocr' AND a.term IN ({slots}) AND r.revision<=? "
        "GROUP BY p.mid ORDER BY n DESC,p.mid LIMIT ?",
        (scope, *words, revision if revision is not None else 2**63 - 1, min(k, 24)),
    )
    return [SearchHit(mid, f"[OCR source={mid}]", n / len(words)) for mid, n in rows]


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
