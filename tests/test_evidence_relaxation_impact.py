"""放宽档证据影响模块的正常、异常与边界行为测试（不触网、不生成）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import evidence_relaxation_impact as impact
from dmsa.errors import DMSAError
from dmsa.memory.adapters import code, verification


class _Tokenizer:
    """按空格切分的假词表，只用于验证计数与窗口指纹。"""

    def encode(self, text: str) -> Any:
        return type("Ids", (), {"ids": text.split()})()

    def decode(self, ids: list[str]) -> str:
        return " ".join(ids)


def _item(project: str = "pkg", noise: str = "noisy", factorial: bool = True) -> dict[str, Any]:
    """构造一条计划项。"""
    return {
        "project": project,
        "task": "ca892b368a535a79cc5e2181d052245b94fd6652",
        "noise": noise,
        "split": "dev",
        "factorial": factorial,
    }


def test_strict_rank_only_accepts_filename_correspondence() -> None:
    """正常路径：严格档只认文件名对应，包范围回退一律降到 0。"""
    assert impact._strict_rank("tests/test_cache.py::test_x", "src/cache.py") == 2
    assert impact._strict_rank("tests/test_arguments.py::test_x", "src/click/core.py") == 0
    assert code.match_rank("tests/test_arguments.py::test_x", "src/click/core.py") == 1


def test_retrieve_restores_the_default_rank_after_each_arm(monkeypatch: pytest.MonkeyPatch) -> None:
    """边界：严格档补丁必须在调用后恢复，否则会污染后续测量。"""
    seen: list[str] = []

    def fake_http(turns: Any, case: Any, mode: int, root: Path) -> tuple[str, float, float]:
        seen.append("strict" if verification.match_rank is impact._strict_rank else "relaxed")
        return "head\nbody", 1.0, 1.0

    monkeypatch.setattr(impact, "_http", fake_http)
    monkeypatch.setattr(impact, "item_inputs", lambda item, labs: (Path("."), {}, []))

    assert impact._retrieve(_item(), [Path(".")], "strict") == "head\nbody"
    assert verification.match_rank is code.match_rank
    assert impact._retrieve(_item(), [Path(".")], "relaxed") == "head\nbody"

    assert seen == ["strict", "relaxed"]
    assert verification.match_rank is code.match_rank


def test_measure_reports_change_and_token_delta(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常路径：两档证据不同即记为变化，并给出 token 差与历史复现标记。"""
    calls = {"n": 0}

    def fake_http(turns: Any, case: Any, mode: int, root: Path) -> tuple[str, float, float]:
        calls["n"] += 1
        body = "alpha beta" if calls["n"] == 1 else "alpha beta gamma delta"
        return f"[episode] 症状: x\n{body}", 1.0, 1.0

    monkeypatch.setattr(impact, "_http", fake_http)
    monkeypatch.setattr(impact, "item_inputs", lambda item, labs: (Path("."), {}, []))

    row = impact.measure(_item(), [Path(".")], _Tokenizer(), {"rows": []})

    assert row["changed"] is True
    assert row["token_delta"] == 2
    assert row["sides"]["strict"]["reproduces_history"] is False
    assert row["sides"]["strict"]["episode_lines"] == 1
    assert row["historical_visible_hash"] is None


def test_summarize_splits_all_and_factorial() -> None:
    """边界：汇总同时给出全部题与因子题两组计数。"""
    rows = [
        {
            "project": "a",
            "task": "1111111",
            "noise": "noisy",
            "factorial": True,
            "changed": True,
            "window_changed": True,
            "token_delta": 5,
            "sides": {
                "strict": {"reproduces_history": True},
                "relaxed": {"reproduces_history": False},
            },
        },
        {
            "project": "b",
            "task": "2222222",
            "noise": "relevant",
            "factorial": False,
            "changed": False,
            "window_changed": False,
            "token_delta": 0,
            "sides": {
                "strict": {"reproduces_history": True},
                "relaxed": {"reproduces_history": True},
            },
        },
    ]
    summary = impact.summarize(rows)

    assert summary["all"]["items"] == 2
    assert summary["all"]["changed"] == 1
    assert summary["all"]["strict_reproduces_history"] == 2
    assert summary["all"]["relaxed_reproduces_history"] == 1
    assert summary["all"]["token_delta_total"] == 5
    assert summary["all"]["changed_keys"] == [["a", "1111111", "noisy"]]
    assert summary["factorial"]["items"] == 1
    assert summary["factorial"]["changed"] == 1


def test_run_writes_new_result_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """端到端：结果文件必须写明两档实现方式与汇总，且不覆盖既有文件。"""
    monkeypatch.setattr(impact, "load", lambda path: {"model": "m", "rows": []})
    monkeypatch.setattr(impact, "build_plan", lambda labs, model: [_item()])
    monkeypatch.setattr(impact, "codec", _Tokenizer)
    monkeypatch.setattr(impact, "_http", lambda *args: ("head\nbody", 1.0, 1.0))
    monkeypatch.setattr(impact, "item_inputs", lambda item, labs: (Path("."), {}, []))
    output = tmp_path / "impact.json"

    payload = impact.run(output, tmp_path, tmp_path)

    data = json.loads(output.read_text("utf8"))
    assert data["items"] == 1
    assert data["summary"]["all"]["items"] == 1
    assert "match_rank" in data["strict_implementation"]
    assert "默认实现" in data["relaxed_implementation"]
    assert payload["rows"][0]["project"] == "pkg"


def test_reference_check_compares_only_cached_items(tmp_path: Path) -> None:
    """正常路径 + 边界：只比对缓存里存在的题，缓存缺失时 compared 为 0。"""
    cache = tmp_path / "evidence"
    cache.mkdir()
    raw = "head\nbody"
    (cache / "pkg-ca892b3-noisy.json").write_text(
        json.dumps({"raw": raw, "raw_tokens": 2}, ensure_ascii=False), encoding="utf8"
    )
    row = {
        "project": "pkg",
        "task": "ca892b368a535a79cc5e2181d052245b94fd6652",
        "noise": "noisy",
        "sides": {"strict": {"raw_digest": impact.digest(raw), "raw_tokens": 2}},
    }
    other = {
        "project": "pkg",
        "task": "1111111111111111111111111111111111111111",
        "noise": "relevant",
        "sides": {"strict": {"raw_digest": "x", "raw_tokens": 1}},
    }

    result = impact.reference_check([row, other], tmp_path)

    assert result["compared"] == 1
    assert result["identical"] == 1
    assert result["rows"][0]["cached_raw_tokens"] == 2

    missing = impact.reference_check([row], tmp_path / "nothing")
    assert missing["compared"] == 0
    assert missing["identical"] == 0


def test_missing_history_file_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """异常路径：历史结果文件缺失时必须抛出 DMSAError，而不是给出空对照。"""

    def boom(path: Path) -> dict[str, Any]:
        raise DMSAError("history missing")

    monkeypatch.setattr(impact, "load", boom)
    with pytest.raises(DMSAError):
        impact.run(tmp_path / "out.json", tmp_path, tmp_path)
