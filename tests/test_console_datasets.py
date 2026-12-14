"""数据集注册表与文件浏览/预览接口。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dmsa.console.api import datasets_preview, datasets_registry
from dmsa.console.services import dataset_files
from tests.console_support import build_store, make_client_for


def prepare_datasets(tmp_path: Path) -> Path:
    """写出两个来源的清单与数据集目录，并返回记忆库路径。"""
    datasets = tmp_path / "datasets"
    external = datasets / "external" / "acme__mem"
    external.mkdir(parents=True)
    (external / "notes.md").write_text("# notes\nhello", encoding="utf-8")
    (external / "data.json").write_text(
        json.dumps([{"id": index, "text": "x" * 50} for index in range(30)]), encoding="utf-8"
    )
    (external / "rows.csv").write_text("id,text\n1,a\n2,b\n", encoding="utf-8")
    (external / "sample.parquet").write_bytes(b"PAR1")
    (datasets / "_manifest.json").write_text(
        json.dumps(
            {
                "_meta": {"fetched_at": "2026-12-05"},
                "gh:acme/mem": {
                    "status": "ok",
                    "path": "external/acme__mem",
                    "bytes": 4096,
                    "files": 4,
                },
                "acme/missing": {
                    "status": "ok",
                    "path": "external/absent",
                    "bytes": 1,
                    "files": 1,
                },
            }
        ),
        encoding="utf-8",
    )
    vertical = tmp_path / "data" / "vertical-eval"
    (vertical / "hf" / "acme__ds").mkdir(parents=True)
    (vertical / "hf" / "acme__ds" / "train.jsonl").write_text(
        '{"a": 1}\n{"a": 2}\n', encoding="utf-8"
    )
    (vertical / "MANIFEST.json").write_text(
        json.dumps(
            {
                "generated_at": "2026-12-06T00:00:00+0800",
                "entries": {
                    "acme-ds": {
                        "id": "acme-ds",
                        "kind": "hf",
                        "repo": "acme/ds",
                        "url": "https://huggingface.co/datasets/acme/ds",
                        "license": "mit",
                        "note": "fixture",
                        "local_dir": "hf/acme__ds",
                        "files": [
                            {"path": "train.jsonl", "bytes": 18, "sha256": "x", "seconds": 0.0}
                        ],
                    },
                    "evil": {
                        "id": "evil",
                        "kind": "hf",
                        "repo": "evil/ds",
                        "url": "",
                        "license": "unknown",
                        "note": "",
                        "local_dir": "../../etc",
                        "files": [],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    return build_store(tmp_path / "memory.sqlite")


def test_registry_merges_both_manifests(tmp_path: Path) -> None:
    """两个来源合并成一张表，路径脱敏成相对仓库根的标签。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_registry, database, tmp_path)

    body = client.get("/api/datasets").json()

    assert body["total"] == 4
    assert body["sources"] == {"datasets": 2, "vertical": 2}
    assert body["available"] == 2
    by_key = {item["key"]: item for item in body["items"]}
    assert by_key["gh:acme/mem"]["path"] == "datasets/external/acme__mem"
    assert by_key["gh:acme/mem"]["kind"] == "github"
    assert by_key["acme-ds"]["license"] == "mit"
    assert by_key["acme-ds"]["bytes"] == 18
    assert by_key["acme/missing"]["available"] is False
    assert by_key["evil"]["status"] == "escapes_root"


def test_registry_is_empty_without_manifests(tmp_path: Path) -> None:
    """清单缺失时返回空注册表，而不是 500。"""
    database = build_store(tmp_path / "memory.sqlite")
    client = make_client_for(datasets_registry, database, tmp_path)

    body = client.get("/api/datasets").json()

    assert body["total"] == 0
    assert body["items"] == []


def test_registry_requires_token(tmp_path: Path) -> None:
    """配置令牌后，缺少凭据返回 401。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_registry, database, tmp_path, token="secret")

    assert client.get("/api/datasets").status_code == 401


def test_files_list_dataset_root(tmp_path: Path) -> None:
    """文件列表带相对路径、类型与字节数。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    body = client.get("/api/datasets/gh:acme/mem/files").json()

    names = {item["name"] for item in body["items"]}
    assert names == {"data.json", "notes.md", "rows.csv", "sample.parquet"}
    assert body["path"] == "."
    assert body["truncated"] is False


def test_files_respect_limit(tmp_path: Path) -> None:
    """条数上限生效并标记截断。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    body = client.get("/api/datasets/gh:acme/mem/files", params={"limit": 1}).json()

    assert body["total"] == 1
    assert body["truncated"] is True


def test_files_reject_invalid_depth(tmp_path: Path) -> None:
    """越界深度返回 400。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    response = client.get("/api/datasets/gh:acme/mem/files", params={"depth": 9})

    assert response.status_code == 400
    assert "depth" in response.json()["detail"]


def test_files_reject_path_escape(tmp_path: Path) -> None:
    """越出数据集根目录的路径被拒绝。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    response = client.get("/api/datasets/gh:acme/mem/files", params={"path": "../.."})

    assert response.status_code == 400
    assert "escapes" in response.json()["detail"]


def test_files_reject_unknown_key(tmp_path: Path) -> None:
    """未知数据集 key 返回 400。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    assert client.get("/api/datasets/gh:nope/nope/files").status_code == 400


def test_preview_caps_records(tmp_path: Path) -> None:
    """预览只回显前若干条记录并标记截断。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    body = client.get(
        "/api/datasets/gh:acme/mem/preview", params={"path": "data.json", "limit": 5}
    ).json()

    assert body["preview"] is True
    assert body["kind"] == "array"
    assert len(body["records"]) == 5
    assert body["record_count"] == 30
    assert body["truncated"] is True


def test_preview_reads_jsonl_and_csv(tmp_path: Path) -> None:
    """JSONL 与 CSV 都能预览。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    jsonl = client.get("/api/datasets/acme-ds/preview", params={"path": "train.jsonl"}).json()
    table = client.get("/api/datasets/gh:acme/mem/preview", params={"path": "rows.csv"}).json()

    assert jsonl["kind"] == "jsonl"
    assert jsonl["record_count"] == 2
    assert table["kind"] == "table"
    assert table["columns"] == ["id", "text"]


def test_preview_refuses_oversized_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """超过上限的文件只回元数据与 CLI 提示，绝不解析。"""
    database = prepare_datasets(tmp_path)
    monkeypatch.setattr(dataset_files, "MAX_PREVIEW_BYTES", 8)
    client = make_client_for(datasets_preview, database, tmp_path)

    body = client.get("/api/datasets/gh:acme/mem/preview", params={"path": "data.json"}).json()

    assert body["preview"] is False
    assert "32 MB" in body["reason"]
    assert body["cli_hint"]
    assert body["bytes"] > 8


def test_preview_refuses_binary_file(tmp_path: Path) -> None:
    """二进制格式只回元数据。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    body = client.get("/api/datasets/gh:acme/mem/preview", params={"path": "sample.parquet"}).json()

    assert body["preview"] is False
    assert "parquet" in body["reason"]


def test_preview_rejects_path_escape(tmp_path: Path) -> None:
    """预览拒绝越出数据集根目录的路径。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    response = client.get(
        "/api/datasets/gh:acme/mem/preview", params={"path": "../../memory.sqlite"}
    )

    assert response.status_code == 400


def test_preview_rejects_invalid_limit(tmp_path: Path) -> None:
    """越界 limit 返回 400。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(datasets_preview, database, tmp_path)

    response = client.get(
        "/api/datasets/gh:acme/mem/preview", params={"path": "data.json", "limit": 999}
    )

    assert response.status_code == 400


def test_unknown_key_uses_console_error_mapping(tmp_path: Path) -> None:
    """未知数据集 key 走控制台错误映射（400 + 错误码）。"""
    database = prepare_datasets(tmp_path)
    client: TestClient = make_client_for(datasets_preview, database, tmp_path)

    response = client.get("/api/datasets/unknown/files")

    assert response.status_code == 400
    assert response.json()["code"]
