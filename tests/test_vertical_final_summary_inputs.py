"""最终汇总输入装配的正常、可选与异常路径测试."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.vertical.final_summary_cli import build_parser
from benchmarks.vertical.final_summary_inputs import summary_inputs


def _required_args(tmp_path: Path) -> list[str]:
    """创建六个必需输入并返回最小 CLI 参数."""
    names = ("qa-v2", "retrieval", "hybrid-qa", "model-compare", "forced-compare", "gate-sweep")
    args: list[str] = []
    for name in names:
        path = tmp_path / f"{name}.json"
        path.write_text("{}", encoding="utf-8")
        args.extend([f"--{name}", str(path)])
    args.extend(["--output", str(tmp_path / "summary.json")])
    return args


def test_summary_inputs_defaults_optional_sources_to_none(tmp_path: Path) -> None:
    """正常路径：必需报告加载，可选源为 None 或空列表."""
    args = build_parser().parse_args(_required_args(tmp_path))
    inputs = summary_inputs(args)
    assert inputs["qa_v2"] == {}
    assert inputs["qa_sequence"] is None
    assert inputs["strict_unknown_compare"] is None
    assert inputs["qwen_model_extras"] == []
    assert inputs["oracle_chunk_evidence_rows"] is None
    assert inputs["user_only_500_reports"] == []
    assert inputs["user_only_500_stop_reports"] == []
    assert inputs["gate_combination_qwen"] is None


def test_summary_inputs_loads_repeated_and_evidence(tmp_path: Path) -> None:
    """正常路径：重复模型报告与 JSONL 证据都按参数名加载."""
    extra = tmp_path / "extra.json"
    extra.write_text('{"runs": []}', encoding="utf-8")
    evidence = tmp_path / "oracle.jsonl"
    evidence.write_text('{"question_id": "q1", "evidence": "text"}\n', encoding="utf-8")
    free = tmp_path / "free.json"
    free.write_text('{"runs": [{"spec": {"label": "free"}}]}', encoding="utf-8")
    stop = tmp_path / "stop.json"
    stop.write_text('{"runs": [{"spec": {"label": "stop"}}]}', encoding="utf-8")
    combination = tmp_path / "combination.json"
    combination.write_text('{"models": []}', encoding="utf-8")
    diagnostic = tmp_path / "diagnostic512.json"
    diagnostic.write_text('{"runs": [{"spec": {"label": "qwen4b-512"}}]}', encoding="utf-8")
    args = build_parser().parse_args(
        [
            *_required_args(tmp_path),
            "--qwen-model-extra",
            str(extra),
            "--oracle-chunk-evidence",
            str(evidence),
            "--user-only-500-report",
            str(free),
            "--user-only-500-stop-report",
            str(stop),
            "--gate-combination-qwen",
            str(combination),
            "--qwen-prompt-diagnostic-512",
            str(diagnostic),
        ]
    )
    inputs = summary_inputs(args)
    assert inputs["qwen_model_extras"] == [{"runs": []}]
    assert inputs["oracle_chunk_evidence_rows"][0]["question_id"] == "q1"
    assert inputs["user_only_500_reports"][0]["runs"][0]["spec"]["label"] == "free"
    assert inputs["user_only_500_stop_reports"][0]["runs"][0]["spec"]["label"] == "stop"
    assert inputs["gate_combination_qwen"] == {"models": []}
    assert inputs["qwen_diagnostic_reports"][0]["runs"][0]["spec"]["label"] == "qwen4b-512"


def test_summary_inputs_rejects_non_object_json(tmp_path: Path) -> None:
    """异常路径：顶层数组不能被当成汇总报告静默接受."""
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    args_list = _required_args(tmp_path)
    args_list[1] = str(bad)
    args = build_parser().parse_args(args_list)
    with pytest.raises(ValueError, match="must be a JSON object"):
        summary_inputs(args)
