"""最终汇总 CLI 的参数定义与输入加载；拆出以遵守 300 行上限."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_result(path: str | Path) -> dict[str, Any]:
    """读取 JSON 结果并确认顶层是对象."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"result must be a JSON object: {path}")
    return payload


def build_parser() -> argparse.ArgumentParser:
    """构造最终汇总命令行参数."""
    parser = argparse.ArgumentParser(description="汇总垂直评测的最终结论")
    parser.add_argument("--qa-v2", required=True)
    parser.add_argument("--retrieval", required=True)
    parser.add_argument("--hybrid-qa", required=True)
    parser.add_argument("--model-compare", required=True)
    parser.add_argument("--forced-compare", required=True)
    parser.add_argument("--gate-sweep", required=True)
    parser.add_argument("--qa-sequence", default=None)
    parser.add_argument("--judge-evaluation", default=None)
    parser.add_argument(
        "--extra-model-compare",
        action="append",
        default=[],
        help="追加的模型对照 JSON，可重复传入（如 14B）",
    )
    parser.add_argument(
        "--prior-compare",
        action="append",
        default=[],
        help="无证据先验对照 JSON，可重复传入以比较 4B/8B",
    )
    parser.add_argument(
        "--strict-unknown-compare",
        default=None,
        help="同证据强化 UNKNOWN 提示的 120 题重放报告",
    )
    parser.add_argument(
        "--embedded-controls-compare",
        default=None,
        help="system 并入 user 文本的 4B 默认/强制控制报告",
    )
    parser.add_argument(
        "--ollama-provenance",
        default=None,
        help="ollama_provenance.py 生成的模型模板溯源 JSON",
    )
    parser.add_argument(
        "--strict-500-compare",
        default=None,
        help="500 题 sparse 冻结证据上的 strict-embedded 重放",
    )
    parser.add_argument(
        "--forced-500-embedded",
        default=None,
        help="同一 500 题证据上的 forced-embedded 配对基线",
    )
    parser.add_argument("--preference-calibration", default=None)
    parser.add_argument("--qwen-retrieval", default=None)
    parser.add_argument("--qwen-qa", default=None)
    parser.add_argument("--qwen-model-compare", default=None)
    parser.add_argument(
        "--qwen-model-extra",
        action="append",
        default=[],
        help="追加同证据 Qwen hybrid 模型报告，可重复传入",
    )
    parser.add_argument(
        "--qwen-prompt-diagnostic",
        action="append",
        default=[],
        help="仅作提示/输出预算诊断的 Qwen 报告，不进入主模型配对",
    )
    parser.add_argument("--token-512-compare", default=None)
    parser.add_argument("--oracle-4b", default=None)
    parser.add_argument("--oracle-chunk-4b", default=None)
    parser.add_argument("--oracle-chunk-evidence", default=None)
    parser.add_argument("--qwen-hybrid-4b-512", default=None)
    parser.add_argument("--qwen-prompt-diagnostic-512", action="append", default=[])
    parser.add_argument("--score-gate-sweep", default=None)
    parser.add_argument("--qwen-score-gate-sweep", default=None)
    parser.add_argument("--gate-frontier-sparse", default=None)
    parser.add_argument("--gate-frontier-qwen-hybrid", default=None)
    parser.add_argument("--gate-combination-qwen", default=None)
    parser.add_argument("--gate-combination-sparse", default=None)
    parser.add_argument("--user-only-500-report", action="append", default=[])
    parser.add_argument("--user-only-500-stop-report", action="append", default=[])
    parser.add_argument("--output", required=True)
    return parser


def optional(path: str | None) -> dict[str, Any] | None:
    """路径为空时返回 None，否则加载 JSON."""
    return load_result(path) if path else None
