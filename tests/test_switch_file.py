"""功能开关文件的读取优先级、横评快照和命名项目的单向同步。"""

from pathlib import Path
from typing import cast

import httpx
import pytest

from dmsa.config import load_switches
from dmsa.console.comparison.profiles import OPTIONS, project_profile
from dmsa.errors import ConfigError, ConsoleError, InvalidConfigValueError
from dmsa.memory import CodingMemory, SearchPolicy, load_policy
from scripts.dmsa_switches import NAME, sync_project
from tests.console_support import make_client


@pytest.fixture
def switches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DMSA_SWITCHES_FILE", raising=False)
    monkeypatch.delenv("DMSA_FEATURE_RECHECK", raising=False)
    path = tmp_path / "dmsa.toml"
    path.write_text(
        '[storage]\npath="must-not-appear"\n[features]\nrecheck=1\ncjk_bigrams=true\n'
        '[comparison]\nextraction="rules"\n[comparison.features]\nrecheck=2\n',
        encoding="utf-8",
    )
    return path


def test_default_file_and_explicit_policy(switches: Path, tmp_path: Path) -> None:
    assert load_switches() == (
        {"recheck": 1, "cjk_bigrams": True},
        {"features": {"recheck": 2}, "extraction": "rules"},
    )
    for explicit in (None, SearchPolicy()):
        memory = CodingMemory(tmp_path / f"test-{explicit is None}.db", policy=explicit)
        try:
            assert memory.policy.recheck == int(explicit is None)
            assert memory.policy.cjk_bigrams is (explicit is None)
        finally:
            memory.close()


def test_file_precedence(switches: Path) -> None:
    selected = switches.with_name("other.toml")
    selected.write_text("[features]\nrecheck=2", encoding="utf-8")
    env = {"DMSA_SWITCHES_FILE": str(selected)}
    assert load_policy(environ=env).recheck == 2
    assert load_policy(environ={**env, "DMSA_FEATURE_RECHECK": "off"}).recheck == 0
    assert load_policy(environ={}).recheck == 1
    with pytest.raises(ConfigError):
        load_switches({"DMSA_SWITCHES_FILE": str(switches.with_name("missing.toml"))})


@pytest.mark.parametrize("data", [b"[bad", b"features=false", b"comparison=1", b"\xff"])
def test_bad_toml(switches: Path, data: bytes) -> None:
    switches.write_bytes(data)
    with pytest.raises(ConfigError):
        load_switches()
    with pytest.raises(ConsoleError):
        project_profile({})


@pytest.mark.parametrize("line", ["rechek=1", "recheck=3", "recheck=true", "cjk_bigrams=1"])
def test_bad_shared_value(switches: Path, line: str) -> None:
    switches.write_text("[features]\n" + line, encoding="utf-8")
    with pytest.raises(InvalidConfigValueError):
        load_policy()
    with pytest.raises(ConsoleError):
        project_profile({})


def test_file_inheritance(switches: Path) -> None:
    switches.write_text("[features]\nrecheck=2\ncjk_bigrams=false", encoding="utf-8")
    assert project_profile({})["lexical"] == "legacy"
    assert project_profile({k: vals[0] for k, vals in OPTIONS.items()})["features"]["recheck"] == 2
    assert project_profile({"features": {"recheck": 0}})["features"]["recheck"] == 0
    switches.write_text('[comparison]\nfusion="weighted_rrf"', encoding="utf-8")
    with pytest.raises(ConsoleError):
        project_profile({})


def test_control_panel_snapshot_and_invalid_file(switches: Path, tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    path.touch()
    with make_client(path, tmp_path, allow_writes=True) as client:
        data = client.get("/api/systems")
        assert "must-not-appear" not in data.text
        defaults = data.json()["retrieval_defaults"]
        assert defaults["features"]["recheck"] == 2
        assert defaults["extraction"] == "rules"
        body = {
            "name": "snapshot",
            "adapter_type": "local_python",
            "connection": {"arm": "dmsa", "retrieval": {"features": {"source_span": 1}}},
        }
        saved = client.post("/api/systems", json=body).json()
        assert saved["connection"]["retrieval"]["features"]["source_span"] == 1
        switches.write_text("[features]\nrecheck=0", encoding="utf-8")
        now = client.get("/api/systems").json()
        assert now["retrieval_defaults"]["features"]["recheck"] == 0
        assert now["items"][0]["connection"]["retrieval"]["features"]["recheck"] == 2
        switches.write_text("[bad", encoding="utf-8")
        failed = client.get("/api/systems").json()
        assert "retrieval_error" in failed
        assert "retrieval_defaults" not in failed
        assert failed["items"] == now["items"]
        assert project_profile(defaults) == defaults


def test_sync_one_project(switches: Path, tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    path.touch()
    with make_client(path, tmp_path, allow_writes=True) as client:
        http = cast(httpx.Client, client)
        base = project_profile({})
        assert sync_project(http, base) == "已同步"
        assert sync_project(http, base) == "配置已一致"
        assert sync_project(http, {**base, "extraction": "raw"}) == "已同步"
        items = client.get("/api/systems").json()["items"]
        assert len(items) == 1
        assert items[0]["connection"]["retrieval"]["extraction"] == "raw"
        key = items[0]["id"]
        client.patch(
            "/api/systems/" + key, json={"name": NAME, "version": "custom"}
        ).raise_for_status()
        with pytest.raises(ConsoleError):
            sync_project(http, base)
        assert client.get("/api/systems/" + key).json()["version"] == "custom"
