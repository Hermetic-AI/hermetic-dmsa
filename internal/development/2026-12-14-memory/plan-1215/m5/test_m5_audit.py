"""用三道公开预演题检查评测完整性，不涉及新题及交接种子。"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from m5_run import ARMS, content, sha, store
from m5_stats import interval, review


@pytest.fixture
def smoke(tmp_path: Path) -> Path:
    """复制一次预演，负例只写入独立临时目录。"""
    source = Path(os.environ["M5_SMOKE"])
    assert content(source / "manifest.json")["smoke"] is True
    return shutil.copytree(source, tmp_path / "preflight")


def test_positive(smoke: Path) -> None:
    """15 组逐条复算，输入题对数不随组数增加。"""
    r = review(smoke)
    assert r["all_recomputed"]
    assert set(r["arms"]) == set(ARMS)
    assert all(a["total"] == 3 for a in r["arms"].values())
    assert r["comparisons"]["core_02_vs_core_01_05"]["delta"] == 0


@pytest.mark.parametrize("item", ["policy", "records", "verdict", "id", "plan", "metric"])
def test_negative(smoke: Path, item: str) -> None:
    """错误配置、记录替换、判分篡改、其他批次及统计错误均不能过。"""
    file = smoke / "baseline.json"
    data = content(file)
    if item == "policy":
        data["features"]["recheck"] = 1
    elif item == "records":
        raw = smoke / "baseline.json.gz"
        shutil.copyfile(smoke / "only_01.json.gz", raw)
        data["archive_sha256"] = sha(raw)
    elif item == "verdict":
        data["cases"][0]["passed"] = not data["cases"][0]["passed"]
    elif item == "id":
        data["run_id"] = "other"
    elif item == "plan":
        data["cases"][1]["plan_digest"] = "other"
    else:
        data["metrics"]["run_incomplete"]["numerator"] = 1
    file.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(AssertionError):
        review(smoke)


def test_preserve_archive(tmp_path: Path) -> None:
    """重跑需新目录，旧记录不被覆盖。"""
    path = tmp_path / "item.json"
    store(path, {"a": 1})
    with pytest.raises(FileExistsError):
        store(path, {"a": 2})
    assert content(path) == {"a": 1}


def test_paired() -> None:
    """同族等权、成对抽样与逐一删族敏感性。"""
    assert interval([0.0] * 12)["ci95"] == [0.0, 0.0]
    out = interval([-1.0, 1.0])
    assert out["delta"] == 0.0
    assert out["ci95"] == [-1.0, 1.0]
    assert out["leave_one_out"] == [1.0, -1.0]
