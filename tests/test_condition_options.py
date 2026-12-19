"""独立条件实验的配置和排序约束。"""

from pathlib import Path

import pytest

from benchmarks.comparison.condition_options import rank
from dmsa.console.comparison.profiles import needs_models, profile
from dmsa.errors import ConsoleError
from tests.console_support import make_client


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("adaptive_schema", "shadow"),
        ("adaptive_schema", "rank"),
        ("adaptive_schema", "aware"),
        ("adaptive_schema", "recall"),
        ("adaptive_schema", "revision"),
        ("adaptive_schema", "semantic"),
        ("adaptive_schema", "compiled"),
        ("adaptive_schema", "verified"),
        ("adaptive_schema", "domain"),
        ("adaptive_schema", "layers"),
        ("semantic_conditions", "scan"),
        ("domain_revision", "proposal"),
    ],
)
def test_modes(key: str, value: str, tmp_path: Path) -> None:
    data = {key: value}
    assert needs_models({"retrieval": profile(data)})
    with pytest.raises(ConsoleError):
        profile({**data, "features": {"scope_revision": 0}})
    with pytest.raises(ConsoleError):
        profile({key: "invalid"})
    path = tmp_path / "db"
    path.touch()
    with make_client(path, tmp_path, allow_writes=True, allow_models=True) as client:
        assert client.get("/api/systems").json()["condition_trials"]
        assert client.get("/api/systems").json()["field_search_trials"]
        assert client.get("/api/systems").json()["semantic_revision_trials"]
        assert client.get("/api/systems").json()["domain_layer_trials"]
        config = {
            "name": "test",
            "adapter_type": "local_python",
            "connection": {"arm": "dmsa", "retrieval": data},
        }
        result = client.post("/api/systems", json=config).json()
        assert result["connection"]["retrieval"][key] == value


def test_noop_and_conflict() -> None:
    assert profile({}) == profile({"adaptive_schema": "off"})
    with pytest.raises(ConsoleError):
        profile({"adaptive_schema": "rank", "features": {"evidence_sets": 1}})
    with pytest.raises(ConsoleError):
        profile({"adaptive_schema": "rank", "reranker": "qwen3-8b"})


def test_rank_only_grounded() -> None:
    field = {
        "name": "机场",
        "subject": "航班",
        "quote": "虹桥出发",
        "state": "bound",
        "value": "虹桥",
    }
    log = {"conditions": {"messages": [{"origin": 2, "fields": [field]}]}}
    assert rank("哪个机场", [1, 2], ["计划", "虹桥出发"], log) == [1, 0]
    assert rank("哪个机场", [1, 2], ["计划", "其他"], log) == [0, 1]
    assert rank("哪个机场", [1, 3], ["计划", "虹桥出发"], log) == [0, 1]
