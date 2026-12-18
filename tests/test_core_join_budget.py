"""核心检索的整段计费与必要前提交付回归。"""

from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.evidence_pack import build_hits
from tests.support_state_support import CONCLUSION, POLICY, QUERY, add, client, http_add

CORE = SearchPolicy(scope_revision=1, support_state=1)
TRAVEL = "I am travelling to Lisbon next week."
CITATION = f"{CONCLUSION}\nThis is because {POLICY[:-1]} and i{TRAVEL[1:]}"


@pytest.mark.parametrize(
    ("chars", "tokens", "k"), [(684, 171, 5), (683, 171, 5), (684, 170, 5), (120000, 32000, 2)]
)
def test_core_http(tmp_path: Path, chars: int, tokens: int, k: int) -> None:
    """双换行计费，足额保留完整组，任何一项不足都不能留下无依据结论。"""
    policy = replace(CORE, max_chars=chars, max_tokens=tokens)
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem, client(mem) as http:
        for index, text in enumerate(
            (TRAVEL, POLICY, CITATION, "The invoice archive is due on Friday.")
        ):
            http_add(http, str(index), text, user="test")
        result = http.post(
            "/search", json={"user_id": "test", "query": QUERY, "top_k": k, "repo": ""}
        )
        assert result.status_code == 200
        contents = [row["content"] for row in result.json()["data"]]
        joined = "\n\n".join(contents)
        assert len(joined) <= chars
        assert estimate_tokens(joined) <= tokens
        bodies = [v.split("\n", 1)[1] for v in contents]
        assert POLICY in bodies
        if (chars, tokens, k) == (684, 171, 5):
            assert bodies == [CITATION, POLICY, TRAVEL]
            assert (len(joined), estimate_tokens(joined)) == (684, 171)
        else:
            assert not any(CONCLUSION in body for body in bodies)
            assert set(bodies) <= {POLICY, TRAVEL}


@pytest.mark.parametrize("level", [1, 2])
def test_core_token_rounding(tmp_path: Path, level: int) -> None:
    """两个单条恰为四字节倍数，额外分隔符独占一个估算 token。"""
    policy = replace(CORE, support_state=level)
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem:
        for n, line in enumerate(("Orchid ticket color is blue.", "Orchid owner is Dan.")):
            add(mem, str(n), line)
        full = mem.search("Orchid", "u", 2)
        assert len(full) == 2
        separate = sum(estimate_tokens(h.content) for h in full)
        text = "\n\n".join(h.content for h in full)
        assert estimate_tokens(text) == separate + 1
        assert mem.search("Orchid", "u", 2, replace(policy, max_tokens=separate)) == full[:1]
        assert mem.search("Orchid", "u", 2, replace(policy, max_tokens=separate + 1)) == full


def test_no_recovery_of_denied_premise(tmp_path: Path) -> None:
    """授权集合缺一项时，不能补回该来源，也不能留下失去依据的结论。"""
    with closing(CodingMemory(tmp_path / "db", policy=CORE)) as mem:
        for n, text in enumerate((TRAVEL, POLICY, CITATION)):
            add(mem, str(n), text)
        full = mem.search(QUERY, "u", 5)
        assert len(full) == 3
        allowed = frozenset(h.id for h in full if not h.content.endswith(TRAVEL))
        assert len(allowed) == 2
        hits = build_hits(
            mem.store,
            "u",
            [h.id for h in full],
            {h.id: h.score for h in full},
            5,
            CORE,
            query=QUERY,
            allowed_ids=allowed,
        )
        assert [h.content.split("\n", 1)[1] for h in hits] == [POLICY]
        assert {h.id for h in hits} <= allowed
