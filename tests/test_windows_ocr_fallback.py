"""OCR 可选回退只接收受限的词框，失败保持原图能力。"""

import json
import subprocess
from types import SimpleNamespace

from dmsa.memory.adapters import media


def image():
    return media.ImagePart(0, "image/png", "x", "0", b"image")


def test_windows_fallback_when_tesseract_absent(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)
    monkeypatch.setattr(media.sys, "platform", "win32")
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(
        media.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(stdout=json.dumps([["CODE41", 10, 20, 30, 40]]).encode()),
    )
    assert media.ocr_boxes(image()) == [["CODE41", 10, 20, 30, 40]]


def test_missing_optional_engine_or_invalid_reply_is_safe(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)
    monkeypatch.setattr(media.sys, "platform", "win32")
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda _: None)
    assert media.ocr_boxes(image()) == []
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(
        media.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=b'[["bad", -1, 2, 3, 4]]')
    )
    assert media.ocr_boxes(image()) == []


def test_existing_tesseract_takes_precedence(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: "tesseract")
    monkeypatch.setattr(
        media, "_windows_ocr_boxes", lambda _: (_ for _ in ()).throw(AssertionError())
    )
    monkeypatch.setattr(
        media.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            stdout=b"header\n5\t1\t1\t1\t1\t1\t10\t20\t30\t40\t98\tCODE41\n"
        ),
    )
    assert media.ocr_boxes(image()) == [["CODE41", 10, 20, 30, 40]]


def test_timeout_and_non_windows_preserve_original_image_path(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda _: None)
    monkeypatch.setattr(media.sys, "platform", "linux")
    assert media.ocr_boxes(image()) == []
    monkeypatch.setattr(media.sys, "platform", "win32")
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda _: object())

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("ocr", 3)

    monkeypatch.setattr(media.subprocess, "run", timeout)
    assert media.ocr_boxes(image()) == []
