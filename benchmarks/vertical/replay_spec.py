"""replay_compare 的模型规格解析与 system 提示选择."""

from __future__ import annotations

import json
from typing import Any

from benchmarks.vertical.qa_text import (
    ANSWER_ANYWAY_PROMPT,
    NO_MEMORY_PRIOR_PROMPT,
    STRICT_UNKNOWN_PROMPT,
    SYSTEM_PROMPT,
)

REQUIRED_SPEC_FIELDS = ("label", "model", "base_url", "protocol")
PROMPT_MODES = ("memory", "strict_unknown", "answer_anyway", "prior")


def parse_spec(raw: str | dict[str, Any]) -> dict[str, str]:
    """解析并校验一个模型规格（JSON 字符串或已解析的对象）."""
    if isinstance(raw, str):
        try:
            spec = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"spec is not valid JSON: {raw}") from exc
    else:
        spec = dict(raw)
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object")
    missing = [field for field in REQUIRED_SPEC_FIELDS if not spec.get(field)]
    if missing:
        raise ValueError(f"spec missing fields: {missing}")
    if spec["protocol"] not in ("ollama", "openai"):
        raise ValueError(f"unsupported protocol: {spec['protocol']}")
    if spec.get("prompt_mode", "memory") not in PROMPT_MODES:
        raise ValueError(f"unsupported prompt_mode: {spec.get('prompt_mode')}")
    spec.setdefault("api_key_env", "DMSA_BENCH_API_KEY")
    spec.setdefault("embed_system_in_prompt", "false")
    spec.setdefault("send_system_role", "true")
    spec.setdefault("stop_at_newline", "false")
    _normalize_bool(spec, "send_system_role")
    _normalize_bool(spec, "stop_at_newline")
    return {key: str(value) for key, value in spec.items()}


def _normalize_bool(spec: dict[str, Any], field: str) -> None:
    """接受布尔值或 true/false 字符串；拒绝 1 等等价但含糊的输入."""
    value = spec[field]
    if isinstance(value, bool):
        spec[field] = str(value).lower()
    elif isinstance(value, str) and value.lower() in ("true", "false"):
        spec[field] = value.lower()
    else:
        raise ValueError(f"{field} must be true or false")


def system_prompt(prompt_mode: str, forced: bool) -> str:
    """按 prompt_mode/force_answer 选择 system 文本."""
    if prompt_mode == "prior":
        return NO_MEMORY_PRIOR_PROMPT
    if prompt_mode == "strict_unknown":
        return STRICT_UNKNOWN_PROMPT
    if forced or prompt_mode == "answer_anyway":
        return ANSWER_ANYWAY_PROMPT
    return SYSTEM_PROMPT
