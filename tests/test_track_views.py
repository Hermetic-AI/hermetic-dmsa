"""文本时序、两跳和图片保真走真实 HTTP 合约。"""

import base64
import io

from fastapi.testclient import TestClient
from PIL import Image

from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory


def api(tmp_path):
    mem = CodingMemory(tmp_path / "mem.db")
    client = TestClient(create_app(mem, "key"), headers={"X-Api-Key": "key"})
    return mem, client


def add(client, key, content, repo="a"):
    return client.post(
        "/add",
        json={
            "user_id": "u",
            "repo": repo,
            "request_id": key,
            "session_id": "s",
            "messages": [{"role": "user", "content": content}],
        },
    )


def search(client, query, repo="a", **kwargs):
    return client.post("/search", json={"query": query, "user_id": "u", "repo": repo, **kwargs})


def test_two_time_axes_and_join(tmp_path):
    mem, client = api(tmp_path)
    add(client, "1", "Alice reports to Bob.")
    add(client, "2", "Bob lives in Paris from 2020-01-01.")
    add(client, "3", "Bob moved to Rome from 2023-01-01.")
    q = "Where does Alice's manager live?"
    now = search(client, q, valid_at="2024-01-01", options=["Paris", "Rome"]).json()["data"]
    assert len(now) == 1
    assert "Rome" in now[0]["content"]
    assert "Alice" in now[0]["content"]
    for params in ({"valid_at": "2022-01-01"}, {"known_at_revision": 2}):
        past = search(client, q, **params).json()["data"]
        assert len(past) == 1
        assert "Paris" in past[0]["content"]
        assert "Rome" not in past[0]["content"]
    assert search(client, q, repo="b").json()["data"] == []
    assert search(client, q, valid_at="2023-02-31").status_code == 422
    mem.close()


def test_explicit_temporary_interval_restores_long_term_fact(tmp_path):
    mem, client = api(tmp_path)
    add(client, "1", "Alice lives in Paris from 2020-01-01.")
    add(client, "2", "Alice temporarily lives in Berlin from 2024-03-04 until 2024-03-11.")
    query = "Where does Alice live?"
    during = search(client, query, valid_at="2024-03-06").json()["data"]
    after = search(client, query, valid_at="2024-03-11").json()["data"]
    assert "Berlin" in during[0]["content"]
    assert "temporarily lives" in during[0]["content"]
    assert "Paris" in after[0]["content"]
    mem.close()


def test_alias_requires_visible_unambiguous_source(tmp_path):
    mem, client = api(tmp_path)
    add(client, "1", "Alice lives in Rome from 2024-01-01.")
    add(client, "2", "Alice is also known as Ally.")
    hits = search(client, "Where does Ally live?", valid_at="2024-02-01").json()["data"]
    assert "Rome" in hits[0]["content"]
    assert "Alice is also known as Ally." in hits[0]["content"]
    assert hits[0]["content"].count("[source=") == 2
    before = search(client, "Where does Ally live?", known_at_revision=1).json()["data"]
    assert not before or "known as Ally" not in before[0]["content"]
    add(client, "3", "Bob is also known as Ally.")
    ambiguous = search(client, "Where does Ally live?").json()["data"]
    assert not ambiguous or "known as Ally" not in str(ambiguous[0]["content"])
    assert search(client, "Where does Ally live?", repo="other").json()["data"] == []
    mem.close()


def test_alias_migration_from_existing_messages(tmp_path):
    mem, client = api(tmp_path)
    add(client, "1", "Alice lives in Rome from 2024-01-01.")
    add(client, "2", "Alice is also known as Ally.")
    with mem.store.db:
        mem.store.db.execute("DELETE FROM temporal_facts WHERE relation='alias'")
        mem.store.db.execute("DELETE FROM metadata WHERE key='temporal_alias_v1'")
    mem.close()
    mem, client = api(tmp_path)
    hits = search(client, "Where does Ally live?", valid_at="2024-02-01").json()["data"]
    assert "Rome" in hits[0]["content"]
    assert "Alice is also known as Ally." in hits[0]["content"]
    mem.close()


def image_part(color):
    buf = io.BytesIO()
    Image.new("RGB", (32, 20), color).save(buf, format="PNG")
    return {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()},
    }


def test_image_roundtrip_order_scope_restart_and_retry(tmp_path):
    mem, client = api(tmp_path)
    red = image_part("red")
    original = [
        {"type": "text", "text": "ticket Alpha "},
        red,
        {"type": "text", "text": " at noon"},
    ]
    assert add(client, "1", original).status_code == 200
    assert add(client, "1", original).status_code == 200
    assert add(client, "1", [image_part("blue")]).status_code == 409
    assert add(client, "2", original).status_code == 200
    assert mem.store.db.execute("SELECT count(*) FROM media_assets").fetchone()[0] == 1
    assert mem.store.db.execute("SELECT count(*) FROM media_parts").fetchone()[0] == 6
    mem.close()
    mem, client = api(tmp_path)
    assert search(client, [red]).json()["data"][0]["content"] == original
    assert search(client, [red], repo="b").json()["data"] == []
    assert search(client, [red], known_at_revision=0).json()["data"] == []
    assert isinstance(search(client, "ticket Alpha").json()["data"][0]["content"], str)
    mem.delete_scope("u")
    assert search(client, [red]).json()["data"] == []
    mem.close()


def test_invalid_image_leaves_no_partial_write(tmp_path):
    mem, client = api(tmp_path)
    for url in (
        "https://invalid.example/image.jpg",
        "data:image/png;base64,@@@@",
        "data:image/png;base64,ZmFrZQ==",
    ):
        response = add(
            client,
            "1",
            [{"type": "text", "text": "partial"}, {"type": "image_url", "image_url": {"url": url}}],
        )
        assert response.status_code == 422
        assert search(client, "partial").json()["data"] == []
    mem.close()


def test_ocr_crop_uses_real_pixels_and_original_scope(tmp_path, monkeypatch):
    import random

    rng = random.Random(42)
    pixels = rng.randbytes(96 * 96 * 3)
    buf = io.BytesIO()
    Image.frombytes("RGB", (96, 96), pixels).save(buf, format="PNG")
    part = {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()},
    }
    monkeypatch.setattr(
        "dmsa.memory.coding.write_service.ocr_boxes",
        lambda _: [["ABC123", 40, 40, 8, 8], ["T", 10, 10, 5, 5]],
    )
    mem, client = api(tmp_path)
    assert add(client, "r", [part]).status_code == 200
    response = search(client, "What color is label ABC123?").json()["data"]
    cropped = response[0]["content"][0]["image_url"]["url"]
    raw = base64.b64decode(cropped.partition(",")[2])
    assert len(raw) < len(buf.getvalue())
    image = Image.open(io.BytesIO(raw))
    assert image.size == (24, 24)
    assert image.getpixel((8, 8)) == tuple(pixels[(40 * 96 + 40) * 3 : (40 * 96 + 40) * 3 + 3])
    assert search(client, "ABC123 label", repo="b").json()["data"] == []
    mem.close()


def test_ocr_word_boundaries_preserve_cjk_and_reject_partial_identifiers():
    from dmsa.memory.adapters.media import _ocr_mentioned

    assert not _ocr_mentioned("T", "What is CODE41?")
    assert not _ocr_mentioned("CODE4", "What is CODE41?")
    assert _ocr_mentioned("CODE41", "编号CODE41是多少？")
    assert _ocr_mentioned("编号", "请读取编号是多少")
    assert not _ocr_mentioned("", "anything")
