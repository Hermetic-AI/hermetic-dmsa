"""冻结证据重放的规格校验与提示选择测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical.qa_text import (
    ANSWER_ANYWAY_PROMPT,
    NO_MEMORY_PRIOR_PROMPT,
    STRICT_UNKNOWN_PROMPT,
    SYSTEM_PROMPT,
)
from benchmarks.vertical.replay_spec import parse_spec, system_prompt


def _spec(**extra: object) -> dict:
    """构造最小合法规格."""
    return {
        "label": "m",
        "model": "m",
        "base_url": "http://x",
        "protocol": "ollama",
        **extra,
    }


def test_parse_spec_defaults_and_embedded_flag() -> None:
    """正常路径：默认不嵌入 system，显式开关保留."""
    assert parse_spec(_spec())["embed_system_in_prompt"] == "false"
    assert parse_spec(_spec(embed_system_in_prompt="true"))[
        "embed_system_in_prompt"
    ] == "true"
    assert parse_spec(_spec())["send_system_role"] == "true"
    assert parse_spec(_spec())["stop_at_newline"] == "false"


def test_parse_spec_rejects_bad_input() -> None:
    """异常路径：非 JSON、数组、缺字段、未知协议/提示必须拒绝."""
    with pytest.raises(ValueError, match="not valid JSON"):
        parse_spec("nope")
    with pytest.raises(ValueError, match="JSON object"):
        parse_spec("[]")
    with pytest.raises(ValueError, match="missing fields"):
        parse_spec({"label": "a"})
    with pytest.raises(ValueError, match="unsupported protocol"):
        parse_spec(_spec(protocol="grpc"))
    with pytest.raises(ValueError, match="unsupported prompt_mode"):
        parse_spec(_spec(prompt_mode="magic"))
    with pytest.raises(ValueError, match="send_system_role"):
        parse_spec(_spec(send_system_role="sometimes"))
    with pytest.raises(ValueError, match="send_system_role"):
        parse_spec(_spec(send_system_role=1))
    with pytest.raises(ValueError, match="stop_at_newline"):
        parse_spec(_spec(stop_at_newline=1))


def test_parse_spec_normalizes_send_system_role_case() -> None:
    """边界：大写布尔字符串归一为小写，布尔值转为字符串."""
    assert parse_spec(_spec(send_system_role="FALSE"))["send_system_role"] == "false"
    assert parse_spec(_spec(send_system_role=False))["send_system_role"] == "false"


def test_parse_spec_accepts_force_answer_and_num_ctx() -> None:
    """边界：布尔规格统一转字符串，供运行层解析."""
    spec = parse_spec(_spec(force_answer=True, num_ctx=2048))
    assert spec["force_answer"] == "True"
    assert spec["num_ctx"] == "2048"


def test_system_prompt_modes_and_force_precedence() -> None:
    """正常/边界：四种模式分别选提示，强制作答不覆盖 strict/prior."""
    assert system_prompt("memory", False) == SYSTEM_PROMPT
    assert system_prompt("strict_unknown", False) == STRICT_UNKNOWN_PROMPT
    assert system_prompt("answer_anyway", False) == ANSWER_ANYWAY_PROMPT
    assert system_prompt("prior", False) == NO_MEMORY_PRIOR_PROMPT
    assert system_prompt("memory", True) == ANSWER_ANYWAY_PROMPT
    assert system_prompt("strict_unknown", True) == STRICT_UNKNOWN_PROMPT
