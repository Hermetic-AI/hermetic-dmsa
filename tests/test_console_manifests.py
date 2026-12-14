"""清单构建器接口：列出、创建、更新、生成干扰项与导出。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dmsa.console.api import dataset_builder
from dmsa.console.services import manifest_validator
from tests.console_support import make_client_for
from tests.test_console_datasets import prepare_datasets


def manifest_fixture() -> dict[str, Any]:
    """返回一份通过 v1 校验的最小清单。"""
    return {
        "schema_version": 1,
        "dataset": "console-fixture",
        "license": "CC0-1.0",
        "noise_counts": {"low": 1, "medium_low": 3, "medium_high": 6, "high": 10},
        "tasks": [
            {
                "id": "bug-cache-001",
                "kind": "bug",
                "query": "cache refresh race",
                "target_path": "src/cache.py",
                "evidence": "[task=bug-cache-001] race in load_cache",
                "distractors": [
                    {"kind": "irrelevant", "text": f"noise {index}"} for index in range(10)
                ],
            }
        ],
    }


def test_manifests_list_is_empty_without_directory(tmp_path: Path) -> None:
    """清单目录不存在时返回空列表。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path)

    body = client.get("/api/manifests").json()

    assert body["items"] == []
    assert body["total"] == 0


def test_manifest_create_and_list(tmp_path: Path) -> None:
    """新建清单后可在列表里看到摘要。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)

    created = client.post(
        "/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()}
    ).json()
    listed = client.get("/api/manifests").json()

    assert created["created"] is True
    assert created["tasks"] == 1
    assert created["distractors"] == 10
    assert listed["total"] == 1
    assert listed["items"][0]["manifest_id"] == "fixture-1"
    assert listed["items"][0]["valid"] is True


def test_manifest_create_rejects_duplicate(tmp_path: Path) -> None:
    """重复创建返回 400。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    payload = {"manifest_id": "fixture-1", "manifest": manifest_fixture()}
    assert client.post("/api/manifests", json=payload).status_code == 200

    response = client.post("/api/manifests", json=payload)

    assert response.status_code == 400
    assert "already exists" in response.json()["detail"]


def test_manifest_create_rejects_invalid_schema(tmp_path: Path) -> None:
    """未通过 v1 校验的清单不落盘。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    manifest = manifest_fixture()
    manifest["schema_version"] = 2

    response = client.post("/api/manifests", json={"manifest_id": "bad", "manifest": manifest})

    assert response.status_code == 400
    assert "schema_version" in response.json()["detail"]
    assert not (tmp_path / "benchmarks" / "coding" / "manifests" / "bad.json").exists()


def test_manifest_create_rejects_slug_with_separators(tmp_path: Path) -> None:
    """清单 ID 不允许带 ``..`` 或分隔符。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)

    response = client.post(
        "/api/manifests", json={"manifest_id": "../evil", "manifest": manifest_fixture()}
    )

    assert response.status_code == 400
    assert "manifest_id" in response.json()["detail"]


def test_manifest_create_forbidden_without_writes(tmp_path: Path) -> None:
    """未开启写能力时返回 403。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path)

    response = client.post(
        "/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()}
    )

    assert response.status_code == 403


def test_manifest_update_replaces_existing(tmp_path: Path) -> None:
    """PUT 整体替换已存在的清单。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    client.post("/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()})
    updated = manifest_fixture()
    updated["dataset"] = "console-fixture-v2"

    body = client.put("/api/manifests/fixture-1", json={"manifest": updated}).json()

    assert body["created"] is False
    assert body["dataset"] == "console-fixture-v2"


def test_manifest_update_rejects_invalid_manifest(tmp_path: Path) -> None:
    """PUT 同样必须先过校验。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    manifest = manifest_fixture()
    manifest["tasks"][0]["distractors"] = []

    response = client.put("/api/manifests/fixture-1", json={"manifest": manifest})

    assert response.status_code == 400
    assert "distractors" in response.json()["detail"]


def test_manifest_distractors_are_appended(tmp_path: Path) -> None:
    """生成的干扰项追加到任务上，且清单仍然通过校验。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    client.post("/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()})

    body = client.post(
        "/api/manifests/fixture-1/distractors",
        json={"task_id": "bug-cache-001", "count": 4, "seed": 17},
    ).json()

    assert len(body["generated"]) == 4
    assert body["task_distractors"] == 14
    exported = client.get("/api/manifests/fixture-1/export").json()
    manifest_validator.validate_manifest(exported["manifest"])


def test_manifest_distractors_are_deterministic(tmp_path: Path) -> None:
    """同一种子重复生成得到完全相同的结果。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    client.post("/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()})
    payload = {"task_id": "bug-cache-001", "count": 10, "seed": 99, "mode": "replace"}

    first = client.post("/api/manifests/fixture-1/distractors", json=payload).json()
    second = client.post("/api/manifests/fixture-1/distractors", json=payload).json()

    assert first["generated"] == second["generated"]
    assert first["task_distractors"] == 10


def test_manifest_distractors_reject_unknown_task(tmp_path: Path) -> None:
    """未知任务 ID 返回 400。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    client.post("/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()})

    response = client.post(
        "/api/manifests/fixture-1/distractors", json={"task_id": "nope", "count": 2}
    )

    assert response.status_code == 400
    assert "unknown task id" in response.json()["detail"]


def test_manifest_distractors_reject_invalid_count(tmp_path: Path) -> None:
    """越界 count 返回 400。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    client.post("/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()})

    response = client.post(
        "/api/manifests/fixture-1/distractors", json={"task_id": "bug-cache-001", "count": 999}
    )

    assert response.status_code == 400
    assert "count" in response.json()["detail"]


def test_manifest_export_returns_full_body(tmp_path: Path) -> None:
    """导出返回清单全文与文件名。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path, allow_writes=True)
    client.post("/api/manifests", json={"manifest_id": "fixture-1", "manifest": manifest_fixture()})

    body = client.get("/api/manifests/fixture-1/export").json()

    assert body["filename"] == "fixture-1.json"
    assert body["manifest"]["tasks"][0]["id"] == "bug-cache-001"
    assert body["bytes"] > 0


def test_manifest_export_rejects_unknown_id(tmp_path: Path) -> None:
    """未知清单 ID 返回 400。"""
    database = prepare_datasets(tmp_path)
    client = make_client_for(dataset_builder, database, tmp_path)

    assert client.get("/api/manifests/missing/export").status_code == 400
