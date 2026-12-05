"""提示微扰诊断模块的正常、异常与边界行为测试（不触网、不生成）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import prompt_perturbation as perturb
from dmsa.errors import DMSAError

TASK = "ca892b368a535a79cc5e2181d052245b94fd6652"


class _Tokenizer:
    """占位词表：测试里的 context 都是纯文本，不会用到 decode。"""

    def decode(self, ids: list[int]) -> str:  # pragma: no cover - 测试不触发
        raise AssertionError("decode must not be called for text context")


def _cache(exp: Path, repeat: int, key: str, evidence: str, reply: str) -> None:
    """写一条回答缓存，context 为纯文本。"""
    path = exp / "cache" / f"r{repeat}" / f"{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "query\nSource files:\n{}\n" + perturb.MARK + evidence + perturb.SUFFIX + reply
    path.write_text(json.dumps({"context": text}, ensure_ascii=False), encoding="utf8")


def _receipt(
    exp: Path,
    arm: str,
    key: str,
    *,
    repeat: int = 0,
    passed: bool = True,
    noise: str = "noisy",
) -> None:
    """写一条只有首轮 attempt 的回执。"""
    path = exp / "receipts" / f"pkg-{TASK[:7]}" / noise / f"{arm}-r{repeat}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    row: dict[str, Any] = {
        "project": "pkg",
        "task": TASK,
        "noise": noise,
        "repeat": repeat,
        "arm": arm,
        "edit_status": "edited",
        "test_exit": 0 if passed else 1,
        "pass": passed,
        "output_tokens": 110,
        "test_log": "1 failed",
        "attempts": [{"prompt_hash": key}],
    }
    path.write_text(json.dumps(row, ensure_ascii=False), encoding="utf8")


def test_compare_reports_trailing_newline_only_difference(tmp_path: Path) -> None:
    """正常路径：证据只差末尾换行时，提示指纹与回答都不同，pass 变化被记下。"""
    _cache(tmp_path, 0, "base-key", "[episode] \n", "reply-base")
    _cache(tmp_path, 0, "prune-key", "[episode] ", "reply-prune")
    _receipt(tmp_path, "base", "base-key", passed=True)
    _receipt(tmp_path, "base_prune", "prune-key", passed=False)

    result = perturb.compare(tmp_path, "base", "base_prune", _Tokenizer())

    assert result["paired_keys"] == 1
    assert result["evidence_identical"] == 0
    assert result["evidence_identical_ignoring_trailing_space"] == 1
    assert result["prompt_hash_identical"] == 0
    assert result["reply_identical"] == 0
    row = result["rows"][0]
    assert row["evidence_chars"] == [11, 10]
    assert row["pass_changed"] is True
    assert row["arm"]["test_exit"] == 1
    assert result["pass_changed"][0]["project"] == "pkg"


def test_compare_reports_identical_prompts(tmp_path: Path) -> None:
    """边界：证据、提示、回答都一致时所有计数为全等，pass 不变。"""
    _cache(tmp_path, 0, "same-key", "[episode] \n", "reply")
    _receipt(tmp_path, "base", "same-key", passed=True)
    _receipt(tmp_path, "base_window", "same-key", passed=True)

    result = perturb.compare(tmp_path, "base", "base_window", _Tokenizer())

    assert result["evidence_identical"] == 1
    assert result["prompt_hash_identical"] == 1
    assert result["reply_identical"] == 1
    assert result["pass_changed"] == []


def test_missing_cache_entry_and_unknown_arm_raise(tmp_path: Path) -> None:
    """异常路径：臂没有回执、回执没有 attempt、缓存缺失、缺标记都必须报错。"""
    _receipt(tmp_path, "base", "missing-key")
    with pytest.raises(DMSAError):
        perturb.compare(tmp_path, "base", "base_prune", _Tokenizer())
    with pytest.raises(DMSAError):
        perturb.compare(tmp_path, "base", "base", _Tokenizer())

    _receipt(tmp_path, "base_prune", "missing-key")
    with pytest.raises(DMSAError):
        perturb.compare(tmp_path, "base", "base_prune", _Tokenizer())

    _cache(tmp_path, 0, "no-marker", "x", "y")
    path = tmp_path / "cache" / "r0" / "no-marker.json"
    path.write_text(json.dumps({"context": "no markers here"}), encoding="utf8")
    with pytest.raises(DMSAError):
        perturb.prompt_parts({"context": "no markers here"}, _Tokenizer())
    with pytest.raises(DMSAError):
        perturb.prompt_parts({"context": perturb.MARK + "x"}, _Tokenizer())


def test_receipt_without_attempts_raises(tmp_path: Path) -> None:
    """边界：残缺载荷行没有 attempt，必须报错而不是给出空对比。"""
    _cache(tmp_path, 0, "base-key", "e", "r")
    _receipt(tmp_path, "base", "base-key")
    path = tmp_path / "receipts" / f"pkg-{TASK[:7]}" / "noisy" / "base_prune-r0.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "project": "pkg",
                "task": TASK,
                "noise": "noisy",
                "repeat": 0,
                "arm": "base_prune",
                "edit_status": "incomplete_generation",
                "test_exit": None,
                "pass": False,
                "output_tokens": 0,
                "test_log": "",
                "attempts": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf8",
    )
    with pytest.raises(DMSAError):
        perturb.compare(tmp_path, "base", "base_prune", _Tokenizer())
