"""验证连接检查复用状态、失败恢复和配置隔离。"""

import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dmsa.console.comparison import config, health
from dmsa.console.comparison.runner import Runner
from dmsa.console.comparison.store import Json, Store
from dmsa.errors import ConsoleError
from tests.console_support import make_client

URL = "/api/systems"


def client(root: Path) -> TestClient:
    path = root / "db"
    path.touch()
    return make_client(path, root, allow_jobs=True, allow_writes=True)


def register(api: TestClient, name: str) -> str:
    config = {"adapter_type": "local_python", "name": name, "connection": {"arm": "sparse"}}
    return str(api.post(URL, json=config).json()["id"])


def wait(api: TestClient, key: str) -> Json:
    for _ in range(200):
        data = api.get(URL + "/health").json()
        state: Json = data["items"][key]
        if not data["pending"] and state.get("state") not in ("queued", "running"):
            return state
        time.sleep(0.01)
    raise AssertionError("检查未结束")


def test_shared_probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = client(tmp_path)
    key = register(api, "one")
    release = threading.Event()
    calls = []

    def probe(self: Runner, config: Json) -> Json:
        calls.append(config["id"])
        assert release.wait(5)
        return {"ok": True, "memories": [], "audit": "omit"}

    monkeypatch.setattr(Runner, "probe", probe)
    for _ in range(2):
        assert (
            api.post(URL + "/checks", json={"kind": "full", "ids": [key, key]}).status_code == 202
        )
    assert api.get(URL).json()["items"][0]["health"]["state"] in ("queued", "running")
    release.set()
    result = wait(api, key)
    assert result["ready"]
    assert result["last"]["hits"] == 0
    assert "audit" not in result["last"]
    assert calls == [key]
    api = client(tmp_path)
    assert wait(api, key) == result
    assert api.patch(URL + "/" + key, json={"name": "two"}).is_success
    assert wait(api, key)["ready"]
    changed = api.get(URL + "/health", params={"top_k": '{"' + key + '":77}'}).json()["items"][key]
    assert changed["changed"]
    assert not changed["ready"]


def test_light_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api = client(tmp_path)
    keys = [register(api, n) for n in ("a", "b")]
    states = iter(["offline", "offline", "local"])

    def inspect(self: Runner, configs: list[Json]) -> Json:
        assert len(configs) == 1
        return {configs[0]["id"]: next(states)}

    monkeypatch.setattr(Runner, "inspect", inspect)
    for expected in ("unstable", "offline", "local"):
        request = {"kind": "light", "ids": keys, "interval": 0}
        assert api.post(URL + "/checks", json=request).status_code == 202
        for key in keys:
            state = wait(api, key)
            assert state["light"]["state"] == expected
            assert not state["ready"]


def test_ticket_and_interruption(tmp_path: Path) -> None:

    store = Store(tmp_path)
    system = config.system({"adapter_type": "local_python", "name": "sparse"}, "a")

    with store.open(True) as db:
        db.execute("INSERT INTO systems(id,config) VALUES(?,?)", ("a", json.dumps(system)))
        health.save(db, system, {"state": "done", "last": {"id": "t", "ok": True}})
        health.validate(db, system, "t")
        with pytest.raises(ConsoleError):
            health.validate(db, health.configured(system, 7), "t")
        with pytest.raises(ConsoleError):
            health.validate(db, system, "old")
        health.save(db, system, {"id": "new", "state": "running", "last": {"id": "t", "ok": True}})
        with pytest.raises(ConsoleError):
            health.validate(db, system, "t")
    health.Checks(store, True, True)
    with store.open() as db:
        assert health.summary(db, system)["state"] == "interrupted"
        assert not health.summary(db, system)["ready"]
