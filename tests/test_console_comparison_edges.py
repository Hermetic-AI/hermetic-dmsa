"""横评输入边界、配置保护和崩溃恢复。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dmsa.console.comparison import experiments
from dmsa.console.comparison.store import Store
from tests.console_support import make_client
from tests.test_console_comparison import SECRET, cfg, sample, wait


@pytest.fixture
def api(tmp_path: Path) -> TestClient:
    db = tmp_path / "db"
    db.touch()
    return make_client(db, tmp_path, allow_writes=True, allow_jobs=True)


def dataset(api: TestClient, tmp_path: Path) -> str:
    path = tmp_path / "cases.jsonl"
    path.write_text("".join(json.dumps(sample(i)) + "\n" for i in range(20)), encoding="utf8")
    response = api.post("/api/datasets", json={"name": "flight", "source_path": "cases.jsonl"})
    return str(response.json()["id"])


def test_stream_and_seed(api: TestClient, tmp_path: Path) -> None:
    key = dataset(api, tmp_path)
    path = "/api/datasets/" + key
    assert api.get("/api/datasets").json()["registered"][0]["id"] == key
    with (tmp_path / "cases.jsonl").open("a", encoding="utf8") as out:
        out.write("broken tail\n")
    assert len(api.get(path + "/preview?limit=100").json()["items"]) == 10
    assert api.post(path + "/splits", json={"name": "bad"}).status_code == 400
    assert api.get(path + "/splits").json()["items"] == []
    dataset(api, tmp_path)
    for name in ("one", "two"):
        assert api.post(path + "/splits", json={"name": name, "count": 7, "seed": 0}).is_success
    assert api.post(path + "/splits", json={"name": "one"}).status_code == 400
    assert api.post(path + "/splits", json={"name": "large", "count": 21}).status_code == 400
    assert api.post(path + "/splits", json={"name": "negative", "count": -1}).status_code == 400
    with Store(tmp_path / "benchmarks/results/.console-jobs").open() as db:
        sets = [
            [
                r[0]
                for r in db.execute(
                    "SELECT case_id FROM samples WHERE split_id=? ORDER BY position", (row[0],)
                )
            ]
            for row in db.execute("SELECT id FROM splits")
        ]
    assert len(sets) == 2
    assert sets[0] == sets[1]
    assert len(sets[0]) == 7


def test_registration_and_limits(api: TestClient, tmp_path: Path) -> None:
    key = dataset(api, tmp_path)
    for raw in ("../cases.jsonl", "db", "no.json"):
        assert api.post("/api/datasets", json={"name": "x", "path": raw}).status_code == 400
    assert (
        api.post(
            "/api/datasets",
            json={"name": "x", "path": "cases.jsonl", "field_mapping": {"query": "$.["}},
        ).status_code
        == 400
    )
    (tmp_path / "cases.jsonl").write_text((json.dumps(sample(0)) + "\n") * 2, encoding="utf8")
    assert api.post(f"/api/datasets/{key}/splits", json={"name": "full"}).status_code == 400
    assert not api.get("/api/datasets/" + key).json()["splits"]


def test_permissions(tmp_path: Path) -> None:
    db = tmp_path / "db"
    db.touch()
    locked = make_client(db, tmp_path)
    for path in (
        "datasets",
        "systems",
        "systems/x/dry-run",
        "experiments",
        "experiments/x/retry-failed",
    ):
        assert locked.post("/api/" + path, json={}).status_code == 403
    jobs = make_client(db, tmp_path, allow_jobs=True)
    assert (
        jobs.post(
            "/api/experiments",
            json={"system_ids": ["x"], "evaluator_config": {"answer_model": "remote"}},
        ).status_code
        == 403
    )


def test_registry_and_secrets(api: TestClient, tmp_path: Path) -> None:
    path = "/api/systems"
    for key in ("X-API-Key", "Authorization", "X-Token"):
        bad = cfg("http://localhost", "x")
        bad["connection"]["headers"] = {key: SECRET}
        response = api.post(path, json=bad)
        assert response.status_code == 400
        assert SECRET not in response.text
    for url in ("file:///path", "https://user:pw@example.org", "http://host?key=" + SECRET):
        assert api.post(path, json=cfg(url, "x")).status_code == 400
    assert api.post(path, json=[SECRET]).status_code == 400
    item = api.post(path, json=cfg("http://localhost", "x")).json()
    key = item["id"]
    assert item["connection"]["headers"]["Authorization"] == "***"
    assert api.put(path + "/" + key, json=item).is_success
    item["connection"]["base_url"] = "http://different"
    assert api.patch(path + "/" + key, json=item).status_code == 400
    assert api.get(path + "/" + key).json()["name"] == "x"
    assert api.delete(path + "/" + key).is_success
    assert api.get(path + "/" + key).status_code == 400
    assert all(SECRET.encode() not in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())


def test_local_and_errors(api: TestClient, tmp_path: Path) -> None:
    key = dataset(api, tmp_path)
    assert api.post(f"/api/datasets/{key}/splits", json={"name": "mini", "count": 1}).is_success

    def add(name: str) -> str:
        return str(
            api.post("/api/systems", json={"name": name, "adapter_type": "local_python"}).json()[
                "id"
            ]
        )

    ids = [add(name) for name in ("dmsa", "no_memory", "sparse")]
    assert (
        api.post(
            "/api/systems", json={"name": "module", "adapter_type": "local_python"}
        ).status_code
        == 400
    )
    body = {"dataset_id": key, "split_name": "mini", "system_ids": ids}
    for invalid in ([], [ids[0]] * 2, ["missing"]):
        assert api.post("/api/experiments", json=body | {"system_ids": invalid}).status_code == 400
    assert not api.get("/api/experiments").json()["items"]
    exp = api.post("/api/experiments", json=body).json()["id"]
    path = "/api/experiments/" + exp
    assert wait(api, path)["status"] == "completed"
    assert len(api.get(path + "/compare").json()["items"]) == 3
    assert api.get(path + "/cases?diff_only=true").json()["total"] == 0
    assert api.get(path + "/cases?limit=0").status_code == 400
    assert api.get(path + "/compare?group_by=foo").status_code == 400
    assert api.get(path + "/stream", headers={"Last-Event-ID": "bad"}).status_code == 400
    for suffix in ("", "/cases", "/compare", "/stream"):
        assert api.get("/api/experiments/no" + suffix).status_code == 400


def test_restart(api: TestClient, tmp_path: Path) -> None:
    key = dataset(api, tmp_path)
    api.post(f"/api/datasets/{key}/splits", json={"name": "two", "count": 2})
    local = api.post(
        "/api/systems", json={"name": "no_memory", "adapter_type": "local_python"}
    ).json()
    store = Store(tmp_path / "benchmarks/results/.console-jobs")
    exp = experiments.create(
        store, {"dataset_id": key, "split_name": "two", "system_ids": [local["id"]]}, False
    )
    with store.open() as db:
        run, cid = db.execute("SELECT run_id,case_id FROM results LIMIT 1").fetchone()
    experiments.checkpoint(store, run, cid, {"status": "success", "scores": {"f1": 1}})
    restarted = make_client(tmp_path / "db", tmp_path, allow_jobs=True)
    path = "/api/experiments/" + exp
    assert restarted.get(path).json()["runs"][0]["progress"] == {
        "total": 2,
        "completed": 1,
        "failed": 1,
    }
    assert restarted.post(path + "/retry-failed").is_success
    assert wait(restarted, path)["status"] == "completed"
    assert sorted(
        row["results"][0]["attempt"] for row in restarted.get(path + "/cases").json()["items"]
    ) == [1, 2]
