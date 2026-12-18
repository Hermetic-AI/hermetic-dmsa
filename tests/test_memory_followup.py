"""对照短原件的 HTTP 响应、授权链和首次拒绝位置。"""

from pathlib import Path

import pytest

from benchmarks.memory_api.arms import feature_env
from benchmarks.memory_api.replay import replay_side
from benchmarks.memory_api.spec import SideSpec
from dmsa.memory.kernel.search_trace import capture

CORE = ("scope_revision", "support_state")
FULL = (*CORE, "recheck", "source_span", "evidence_sets")
Q = "我要核对青禾社的桌布，只引授权规则和有权人签字的选择。"
G = "青禾社的桌布只授权黄雨一人拍板。"
S = "黄雨签字选定青禾社的桌布为白色。"
R = "青禾社的桌布审批权已撤销。"
T = "青禾社的桌布审批权由黄雨移交给林峰。"
N = "林峰签字选定青禾社的桌布为绿色。"
A = "青禾社的桌布重新授权黄雨一人拍板。"


def _check(
    path: Path,
    switches: tuple[str, ...],
    q: str,
    lines: list[str],
    rev: int | None = None,
    limit: int = 5,
) -> list[str]:
    scope = {"user_id": "localcheck", "repo": "sample"}
    req: dict[str, object] = {**scope, "query": q, "top_k": limit}
    if rev:
        req["known_at_revision"] = rev
    side = SideSpec(
        tuple(
            {
                "request_id": f"r{i}",
                "session_id": f"s{i}",
                **scope,
                "messages": [{"role": "user", "content": line}],
            }
            for i, line in enumerate(lines)
        ),
        ({"probe_id": "p", "request": req},),
    )
    res = replay_side(
        side,
        case_id="check",
        side_name="left",
        workdir=path,
        label="one",
        feature_env=feature_env(switches),
    )
    assert all(
        not r["error"] and r.get("success", True) and r["features"] == r["policy"]
        for r in res.records
    )
    return [h["content"] for h in res.hits["p"]]


@pytest.mark.parametrize("switches", [CORE, FULL])
@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ([G, S], [G, S]),
        ([G, "黄雨青无权决定青禾社的桌布。", S], [G, S]),
        ([G, "黄雨无权决定青禾社的桌布。", S], []),
        ([G, "黄雨已无权决定青禾社的桌布。", S], []),
        ([G, R, S], []),
        ([G, "黄雨已不再负责青禾社的桌布。", S], []),
        ([G, "黄雨 已 无权决定青禾社的桌布。", S], []),
        ([G, T, N, S], [T, N]),
        ([G, T, S], []),
        ([T, N], []),
        ([G, S, R, A], []),
        ([G, R, A, S], [A, S]),
        ([G, T, T.replace("林峰", "赵风"), N], []),
    ],
)
def test_owner_chain(
    tmp_path: Path, switches: tuple[str, ...], lines: list[str], expected: list[str]
) -> None:
    """近名旁人不影响签署，移交和重新授权均要求新签。"""
    with capture() as logs:
        result = _check(tmp_path / "on", switches, Q, lines)
    assert result == _check(tmp_path / "off", switches, Q, lines)
    assert len(logs) == 1
    assert logs[0][-1].stage == "delivery"
    assert "黄雨" not in str(logs)
    assert sorted(x.splitlines()[-1] for x in result) == sorted(expected)
