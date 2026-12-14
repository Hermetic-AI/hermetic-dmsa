"""断点续跑、检查点损坏与单题失败隔离测试."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.vertical import multi_runner


def _record(qid: str) -> dict[str, Any]:
    return {"question_id": qid, "question_type": "t", "question": qid}


def _row(qid: str) -> dict[str, Any]:
    return {
        "question_id": qid,
        "question_type": "t",
        "question": qid,
        "gold_answer": ["a"],
        "arms": {},
    }


def _kwargs(output: Path, **overrides: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "arms": ("no_memory",),
        "output": output,
        "top_k": 5,
        "max_chars": 100,
        "ollama_url": "http://127.0.0.1:11434",
        "model": "fake",
        "chronological": True,
        "gate_min_coverage": 0.5,
        "use_judge": False,
        "use_cjk": False,
        "dump_path": None,
        "resume": False,
        "progress_every": 0,
    }
    params.update(overrides)
    return params


def test_checkpoint_roundtrip_and_corrupt_line(tmp_path: Path) -> None:
    """正常/异常：可读回多行，损坏行被忽略，末行部分写入不影响其余."""
    path = tmp_path / "out.checkpoint.jsonl"
    path.write_text(
        json.dumps(_row("q1")) + "\n" + json.dumps(_row("q2")) + "\n{broken",
        encoding="utf-8",
    )
    rows = multi_runner.load_checkpoint(path)
    assert set(rows) == {"q1", "q2"}
    assert multi_runner.load_checkpoint(tmp_path / "missing") == {}


def test_resume_skips_completed_records(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """正常路径：resume 时已完成题目不再调用模型，新题继续追加."""
    output = tmp_path / "out.json"
    checkpoint = multi_runner.checkpoint_path(output)
    completed_row = _row("q1")
    completed_row["arms"] = {"no_memory": {}}
    checkpoint.write_text(json.dumps(completed_row) + "\n", encoding="utf-8")
    calls: list[str] = []

    def fake_evaluate(record: dict[str, Any], **_: Any) -> dict[str, Any]:
        calls.append(record["question_id"])
        return _row(record["question_id"])

    monkeypatch.setattr(multi_runner, "evaluate_record", fake_evaluate)
    rows, errors, _ = multi_runner.run_records(
        [_record("q1"), _record("q2")], **_kwargs(output, resume=True)
    )
    assert calls == ["q2"]
    assert [row["question_id"] for row in rows] == ["q1", "q2"]
    assert errors == []
    assert len(checkpoint.read_text(encoding="utf-8").splitlines()) == 2


def test_resume_reevaluates_when_requested_arm_missing(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """边界：检查点缺少本次请求的臂时不能直接跳过，必须重新评测."""
    output = tmp_path / "out.json"
    old_row = _row("q1")
    old_row["arms"] = {"no_memory": {}}
    multi_runner.checkpoint_path(output).write_text(
        json.dumps(old_row) + "\n", encoding="utf-8"
    )
    calls: list[str] = []

    def fake_evaluate(record: dict[str, Any], **_: Any) -> dict[str, Any]:
        calls.append(record["question_id"])
        row = _row(record["question_id"])
        row["arms"] = {"no_memory": {}, "sparse_evidence": {}}
        return row

    monkeypatch.setattr(multi_runner, "evaluate_record", fake_evaluate)
    rows, _, _ = multi_runner.run_records(
        [_record("q1")],
        **_kwargs(output, resume=True, arms=("no_memory", "sparse_evidence")),
    )
    assert calls == ["q1"]
    assert set(rows[0]["arms"]) == {"no_memory", "sparse_evidence"}


def test_failure_isolated_and_not_checkpointed(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """异常路径：单题失败记录到 errors 且不写检查点，后续题继续."""
    output = tmp_path / "out.json"

    def fake_evaluate(record: dict[str, Any], **_: Any) -> dict[str, Any]:
        if record["question_id"] == "bad":
            raise RuntimeError("boom")
        return _row(record["question_id"])

    monkeypatch.setattr(multi_runner, "evaluate_record", fake_evaluate)
    rows, errors, _ = multi_runner.run_records(
        [_record("bad"), _record("good")], **_kwargs(output)
    )
    assert [row["question_id"] for row in rows] == ["good"]
    assert errors[0]["question_id"] == "bad"
    assert "RuntimeError: boom" in errors[0]["error"]
    checkpoint = multi_runner.checkpoint_path(output)
    assert "bad" not in checkpoint.read_text(encoding="utf-8")


def test_fresh_run_clears_old_checkpoint(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """边界：非 resume 新 run 删除旧检查点，避免混入历史答案."""
    output = tmp_path / "out.json"
    checkpoint = multi_runner.checkpoint_path(output)
    checkpoint.write_text(json.dumps(_row("old")) + "\n", encoding="utf-8")
    monkeypatch.setattr(
        multi_runner, "evaluate_record", lambda record, **_: _row(record["question_id"])
    )
    rows, _, _ = multi_runner.run_records([_record("new")], **_kwargs(output))
    assert [row["question_id"] for row in rows] == ["new"]
    lines = checkpoint.read_text(encoding="utf-8").splitlines()
    saved = [json.loads(line)["question_id"] for line in lines]
    assert saved == ["new"]
