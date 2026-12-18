"""从 HTTP 验证来源声明、级联撤回、版本和增量计算的边界。"""

from contextlib import closing
from pathlib import Path
from random import Random
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.mcp_server.http import create_app
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.task_lineage import ProjectionCache, Work
from dmsa.memory.kernel.views import EvidenceViews

PROJECT = "星帆项目"
Q = PROJECT + "的上线清单"
NOTICE = "周三发布，必须先通过回归测试。"
A = "【原件 A】" + NOTICE
B = "【转发 B 自 A】"
C = "【转发 C 自 B】"
D = "【原件 D】" + NOTICE


def _write(m: CodingMemory, i: int, body: str, repo: str = "") -> None:
    m.add(str(i), "trial", str(i), [SourceMessage("user", PROJECT + body)], repo=repo)


def _read(
    m: CodingMemory, rev: int | None = None, *, fresh: bool = False, repo: str = ""
) -> dict[str, Any]:
    v = EvidenceViews(m.store) if fresh else m.views
    return v.task_state(Q, "trial", repo, 5, m.policy, rev, None)


@pytest.mark.parametrize(
    "policy",
    [
        SearchPolicy(),
        SearchPolicy(scope_revision=1, support_state=1),
        SearchPolicy(scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1),
    ],
)
def test_http_provenance(tmp_path: Path, policy: SearchPolicy) -> None:
    with (
        closing(CodingMemory(tmp_path / "db", policy=policy)) as m,
        TestClient(create_app(m, "test"), headers={"X-Api-Key": "test"}) as c,
    ):

        def read(**params: Any) -> dict[str, Any]:
            r = c.post(
                "/search",
                json={"query": Q, "user_id": "trial", "options": ["task_state"], **params},
            )
            r.raise_for_status()
            return dict(r.json())

        bodies = [
            A,
            B,
            C,
            "【转发 E 自 A】发布日期为周三，须先通过回归测试。",
            D,
            "【撤回 B】",
            "【撤回 A】",
            "【撤回 D】",
        ]
        checks = [(1, 0), (1, 1), (1, 2), (1, 3), (2, 3), (2, 1), (1, 0), (0, 0)]
        for i, (body, (roots, copies)) in enumerate(zip(bodies, checks, strict=True), 1):
            r = c.post(
                "/add",
                json={
                    "user_id": "trial",
                    "request_id": str(i),
                    "session_id": str(i),
                    "messages": [{"role": "user", "content": PROJECT + body}],
                },
            )
            r.raise_for_status()
            result = read()
            assert result == _read(m, fresh=True)
            if roots:
                assert {hit["value"] for hit in result["data"]} == {"周三", "通过回归测试"}
                for hit in result["data"]:
                    assert hit["lineage"] == {
                        "declared_originals": roots,
                        "forwards": copies,
                        "unmarked": 0,
                    }
                    row = m.store.db.execute(
                        "SELECT text FROM chunks WHERE id=?", (hit["id"],)
                    ).fetchone()
                    assert row[0] == PROJECT + (D if i == 7 else A)
                    assert row[0][hit["start"] : hit["end"]] == hit["content"]
            else:
                assert result["data"] == []
                assert result["state"]["missing"] == ["日期", "要求"]
        assert read(known_at_revision=4)["data"][0]["lineage"]["forwards"] == 3
        assert not read()["data"]


@pytest.mark.parametrize(
    "bad",
    [
        B.replace("自 A", "自 X"),
        "【转发 B 自 B】",
        "【转发 B 自 A】周六发布。",
        "【原件 A】周日发布。",
        "【撤回 Z】",
        "【撤回 A】周一发布。",
        "【原件 Y】",
        "【转发 B 自 A】取消。",
        "【撤回 A】【原件 R】周二发布。",
    ],
)
def test_invalid_lineage_abstains(tmp_path: Path, bad: str) -> None:
    with closing(CodingMemory(tmp_path / "case")) as m:
        _write(m, 1, A)
        assert _read(m)["data"]
        _write(m, 2, bad)
        assert _read(m)["state"]["status"] == "unparsed"
        assert _read(m) == _read(m, fresh=True)
        assert _read(m, 1)["data"]


def test_incremental_and_retraction(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "case")) as m:
        for i, body in enumerate([A, B, "【原件 R】发布日改为周四。", C, "【撤回 R】"], 1):
            _write(m, i, body)
            assert _read(m) == _read(m, fresh=True)
            assert m.views._task_cache.last_work == Work(i - 1, 1)
        result = _read(m)
        assert m.views._task_cache.last_work == Work(5, 0)
        assert result["state"]["missing"] == ["日期"]
        assert [h["field"] for h in result["data"]] == ["要求"]
        assert _read(m, 4)["data"][0]["value"] == "周四"
        assert m.views._task_cache.last_work == Work(0, 4)
        assert _read(m) == result
        assert m.views._task_cache.last_work == Work(5, 0)
        _write(m, 6, "【撤回 A】")
        _write(m, 7, "【转发 Z 自 C】")
        assert _read(m)["state"]["status"] == "unparsed"


def test_identical_retry_does_not_add_support(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "case")) as m:
        _write(m, 1, A)
        expected = _read(m)
        _write(m, 2, A)
        assert _read(m) == expected
        assert expected["data"][0]["lineage"]["declared_originals"] == 1


def test_scopes_and_trust(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "case")) as m:
        _write(m, 1, A)
        _write(m, 1, B, "other")
        assert _read(m, repo="other")["state"]["status"] == "unparsed"
        hit = _read(m)["data"][0]
        epoch = m.store.revision("trial")
        for _ in range(4):
            m.governance.record_verdict("trial", [hit["id"]], contradicted=True)
        assert m.store.revision("trial") == epoch
        assert not _read(m)["data"]
        m.delete_scope("trial")
        assert not _read(m)["data"]
        _write(m, 1, "【原件 A】周日发布。")
        assert _read(m)["data"][0]["value"] == "周日"
        assert m.views._task_cache.last_work == Work(0, 1)


def test_unmarked_and_conflict(tmp_path: Path) -> None:
    with closing(CodingMemory(tmp_path / "case")) as m:
        for i, body in enumerate([NOTICE, A, B, "【原件 D】周五发布。"]):
            _write(m, i, body)
        r = _read(m)
        assert r["state"]["check"] == ["日期"]
        assert r["data"][0]["lineage"] == {"declared_originals": 1, "forwards": 1, "unmarked": 1}
        _write(m, 5, "【撤回 D】")
        assert _read(m)["state"]["status"] == "certain"


def test_prefix_identity_and_eviction() -> None:
    cache = ProjectionCache()

    def compute(body: str, scope: str = "s") -> None:
        assert cache.project(scope, PROJECT, [("same", PROJECT + body)], historical=False)

    compute(A)
    compute(D)
    assert cache.last_work == Work(0, 1)
    for i in range(8):
        compute(A, str(i))
    compute(D)
    assert cache.last_work == Work(0, 1)


def test_every_prefix_matches_rebuild() -> None:
    rng = Random(1217)
    cache = ProjectionCache()
    rows = []
    live: list[str] = []
    for i in range(90):
        if live and rng.random() < 0.25:
            label = rng.choice(live)
            live.remove(label)
            body = f"【撤回 {label}】"
        elif live and rng.random() < 0.4:
            body = f"【转发 F{i} 自 {rng.choice(live)}】"
        else:
            live.append(str(i))
            body = f"【原件 {i}】" + rng.choice(
                [NOTICE, "周四发布。", "发布日改为周五。", "地点=北厅。"]
            )
        rows.append((str(i), PROJECT + body))
        result = cache.project("s", PROJECT, rows, historical=False)
        assert result is not None
        assert result == ProjectionCache().project("s", PROJECT, rows, historical=False)
        assert cache.last_work == Work(i, 1)
