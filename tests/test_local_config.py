"""同一份 TOML 驱动真实 MCP、HTTP、横评、工具与同步脚本。"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from dmsa.config import config_path, load_config, local_data, mcp_defaults
from dmsa.console.cli import build_parser as console_parser
from dmsa.console.comparison.profiles import project_profile
from dmsa.errors import ConfigError
from dmsa.inspect.memory_browser import build_parser as browser_parser
from dmsa.local_config import evaluation_defaults, http_defaults, memory_defaults, project_params
from dmsa.mcp_server.coding_memory import CodingMemoryMCPServer
from dmsa.mcp_server.http.app import create_app
from dmsa.mcp_server.http.cli import build_parser as http_parser
from dmsa.mcp_server.protocol import parse_request
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, load_policy
from scripts.dmsa_switches import sync_project
from tests.coding_memory_mcp_support import call_tool
from tests.console_support import make_client

CONFIG = """
[memory]
database = "private-test.sqlite"
scope = "group"
top_k = 1
rsi = false
[features]
recheck = 1
[comparison]
features = { recheck = 2 }
[evaluation]
port = 25411
workspace = "private-data"
concurrency = 3
timeout_sec = 77
ollama_port = 25412
[search]
candidate_limit = 94
chunk_size = 400
chunk_overlap = 12
[http]
port = 25413
database = ""
dimension = 768
[embedder]
dim = 128
"""


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in os.environ.copy():
        if name.startswith("DMSA_"):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "local.toml"
    path.write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv("DMSA_CONFIG_FILE", str(path))
    return path


def test_single_file(config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = config.with_name("dmsa.toml")
    other.write_text("[memory]\ntop_k=7", encoding="utf-8")
    monkeypatch.setenv("DMSA_SWITCHES_FILE", str(other))
    assert config_path() == config
    assert memory_defaults().scope == "group"
    assert load_config().embedder.dim == 128
    assert mcp_defaults().embedder.dim == 128
    monkeypatch.setenv("DMSA_EMBEDDER__DIM", "192")
    assert mcp_defaults().embedder.dim == 192
    assert load_policy().candidate_limit == 94
    assert load_policy().recheck == 1
    assert project_profile({})["features"]["recheck"] == 2
    assert evaluation_defaults().ollama.endswith(":25412")
    assert evaluation_defaults().url.endswith(":25411")
    monkeypatch.delenv("DMSA_CONFIG_FILE")
    assert memory_defaults().top_k == 7
    assert config_path() == other


def test_startup_defaults(config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory = memory_defaults()
    assert not memory.feedback
    assert console_parser().parse_args([]).database == str(memory.path)
    assert browser_parser().parse_args([]).database == str(memory.path)
    args = http_parser().parse_args([])
    assert args.storage == str(memory.path)
    assert args.port == 25413
    assert args.dimension == 768
    assert args.rsi_enabled == "false"
    monkeypatch.setenv("DMSA_CODING_MEMORY_PATH", "override.db")
    monkeypatch.setenv("DMSA_RSI_ENABLED", "true")
    monkeypatch.setenv("DMSA_EMBEDDING_DIMENSION", "256")
    assert http_parser().parse_args([]).dimension == 256
    assert http_parser().parse_args([]).storage == "override.db"
    assert memory_defaults().feedback
    explicit = http_parser().parse_args(
        ["--port", "9001", "--storage", "manual", "--dimension", "88"]
    )
    assert (explicit.port, explicit.storage, explicit.dimension) == (9001, "manual", 88)


def test_http_mcp_search(config: Path) -> None:
    path = memory_defaults().path
    memory = CodingMemory(path)
    try:
        for i, topic in enumerate(
            ("queue retry callbacks", "resolve failed SSL", "skipped API limits")
        ):
            memory.add(str(i), "user", str(i), [SourceMessage("user", "repair_cache " + topic)])
        assert memory.policy.chunk_size == 400
        server = CodingMemoryMCPServer(memory, "user", path)
        req = parse_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        response = asyncio.run(server.handle(req))
        assert response
        tools = {tool["name"]: tool for tool in response["result"]["tools"]}
        name = "dmsa_coding_memory_search"
        assert tools[name]["inputSchema"]["properties"]["top_k"]["default"] == 1
        with TestClient(create_app(memory, "test")) as client:
            for n in (1, 2):
                query: dict[str, object] = {"query": "queue retry failed SSL"}
                if n == 2:
                    query["top_k"] = n
                payload = call_tool(server, name, query)
                assert len(json.loads(payload["content"][0]["text"])["hits"]) == n
                result = client.post(
                    "/search",
                    headers={"Authorization": "Bearer test"},
                    json={**query, "user_id": "user"},
                )
                assert len(result.json()["data"]) == n
    finally:
        memory.close()


def test_sync_limits(config: Path, tmp_path: Path) -> None:
    db = tmp_path / "main.db"
    db.touch()
    with make_client(db, tmp_path, allow_writes=True) as client:
        defaults = client.get("/api/systems")
        assert "private" not in defaults.text
        assert defaults.json()["parameter_defaults"] == {
            "concurrency": 3,
            "timeout_sec": 77,
            "top_k": 1,
        }
        settings = project_profile({})
        adapter = cast(httpx.Client, client)
        sync_project(adapter, settings)
        before = client.get("/api/systems").json()["items"][0]
        assert before["default_params"] == project_params()
        config.write_text(CONFIG.replace("top_k = 1", "top_k = 4"), encoding="utf-8")
        assert client.get("/api/systems").json()["items"][0] == before
        assert sync_project(adapter, settings) == "已同步"
        assert client.get("/api/systems").json()["items"][0]["default_params"]["top_k"] == 4


@pytest.mark.parametrize("value", ["top_k=0", "top_k=21", "rsi=1", "database=''", "unknown=2"])
def test_bad_memory(config: Path, value: str) -> None:
    config.write_text("[memory]\n" + value, encoding="utf-8")
    with pytest.raises(ConfigError):
        project_params()


@pytest.mark.parametrize(
    "value", ["concurrency=33", "timeout_sec=false", "port=0", "ollama_port=8776", "workspace=''"]
)
def test_bad_console(config: Path, value: str) -> None:
    config.write_text("[evaluation]\n" + value, encoding="utf-8")
    with pytest.raises(ConfigError):
        evaluation_defaults()


@pytest.mark.parametrize("value", ["dimension=0", "port=65536", "profile='other'", "rsi_models=1"])
def test_bad_http(config: Path, value: str) -> None:
    config.write_text("[http]\n" + value, encoding="utf-8")
    with pytest.raises(ConfigError):
        http_defaults()


@pytest.mark.parametrize(
    "value",
    ["chunk_size=1", "candidate_limit=true", "recheck=1", "dense_only=true", "chunk_overlap=2000"],
)
def test_bad_policy(config: Path, value: str) -> None:
    config.write_text("[search]\n" + value, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_policy()
    assert load_policy(SearchPolicy()).candidate_limit == SearchPolicy().candidate_limit


def test_generic_mcp_invalid_dim(config: Path) -> None:
    config.write_text("[embedder]\ndim=0", encoding="utf-8")
    with pytest.raises(ConfigError):
        mcp_defaults()


def test_empty_defaults_and_comments(config: Path) -> None:
    config.write_text("", encoding="utf-8")
    assert local_data() == {}
    assert mcp_defaults().embedder.dim == 64
    assert memory_defaults().top_k == 5
    assert http_defaults().profile == "sparse-dev"
    assert evaluation_defaults().concurrency == 1
    template = Path(__file__).resolve().parents[1] / "dmsa.toml"
    for line in template.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            assert line.partition("#")[2].strip(), line.partition("=")[0]
