"""联合回归只走产品入口，使用合成短原件，不依赖封存题面。"""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.read_frame import ReadFrame
from dmsa.memory.coding.semantic_focus import rules
from tests.support_state_support import add, bodies, client, http_add, http_find

CORE = SearchPolicy(scope_revision=1, support_state=1)
FULL = replace(CORE, recheck=1, evidence_sets=1, source_span=1)
POLICIES = [CORE, replace(CORE, recheck=1), replace(CORE, evidence_sets=1), FULL]
ROLE = "In project Elm, I am appointed as an auditor."
GRANT = "An auditor may inspect invoices."
ASK = "What are my role and permissions for Project Elm?"


@pytest.mark.parametrize("policy", POLICIES)
def test_grant_revoke_and_restart(tmp_path: Path, policy: SearchPolicy) -> None:
    """职位和权限必须同域、同历史版本、同一次交付。撤职后不走回退。"""
    path = tmp_path / "store"
    with closing(CodingMemory(path, policy=policy)) as mem, client(mem) as http:
        http_add(http, "role", ROLE)
        http_add(http, "grant", GRANT, repo="elsewhere")
        http_add(http, "grant", GRANT, user="other")
        assert not http_find(http, ASK)
        http_add(http, "grant", GRANT)
        assert http_find(http, ASK, top_k=2) == [ROLE, GRANT]
        assert not http_find(http, ASK, top_k=1)
        http_add(http, "change", "I am no longer an auditor.")
        assert not http_find(http, ASK)
    with closing(CodingMemory(path, policy=policy)) as mem, client(mem) as http:
        assert not http_find(http, ASK)
        assert http_find(http, ASK, known_at_revision=2) == [ROLE, GRANT]
        assert not http_find(http, ASK, known_at_revision=1)


@pytest.mark.parametrize("policy", POLICIES)
def test_atomic_budget(tmp_path: Path, policy: SearchPolicy) -> None:
    """整组只差一个字符或一个 token 时不留下半条授权。"""
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem:
        add(mem, "grant", GRANT)
        add(mem, "role", ROLE)
        full = mem.search(ASK, "u", 2)
        assert bodies(full) == [ROLE, GRANT]
        text = "\n\n".join(h.content for h in full)
        exact = replace(policy, max_chars=len(text), max_tokens=estimate_tokens(text))
        assert mem.search(ASK, "u", 2, exact) == full
        assert not mem.search(ASK, "u", 2, replace(exact, max_chars=len(text) - 1))
        assert not mem.search(ASK, "u", 2, replace(exact, max_tokens=exact.max_tokens - 1))


@pytest.mark.parametrize("policy", POLICIES)
def test_effective_date(tmp_path: Path, policy: SearchPolicy) -> None:
    """同日生效，写入顺序相反。业务日期与文本冲突时不猜测。"""
    old = "2028-07-02前安装门禁无需复核。"
    new = "自2028-07-02起安装门禁需复核。"
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem, client(mem) as http:
        http_add(http, "new", new)
        http_add(http, "old", old)
        assert http_find(http, "安装门禁", valid_at="2028-07-02") == [new]
        assert http_find(http, "安装门禁", valid_at="2028-07-01") == [old]
        assert not http_find(http, "2027年7月2日安装门禁", valid_at="2028-07-02")
        assert not http_find(http, "安装门禁", valid_at="2028-07-01", known_at_revision=1)


@pytest.mark.parametrize("policy", POLICIES)
def test_revision(tmp_path: Path, policy: SearchPolicy) -> None:
    """先按已知版本切断信息，再由修订语义选择当前值。"""
    question = "展会负责人是谁？"
    old, new = "展会负责人是程姐。", "展会负责人正式改为刘工。"
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem, client(mem) as http:
        http_add(http, "base", old)
        http_add(http, "other", "展会负责人的电话改为一号分机。")
        http_add(http, "update", new)
        assert http_find(http, question) == [new]
        assert http_find(http, question, known_at_revision=2) == [old]
        assert not http_find(http, question, known_at_revision=0)


def test_bounded_short_subject(tmp_path: Path) -> None:
    """三字检索无命中时找回中文短主题；超出有界候选池不作截断推断。"""
    with closing(CodingMemory(tmp_path / "db", policy=CORE)) as mem:
        query = "我去游泳常用哪个包？"
        add(mem, "one", "游泳我用蓝色防水袋。")
        add(mem, "two", "周末带灰色腰包。")
        assert bodies(mem.search(query, "u", 2)) == ["游泳我用蓝色防水袋。"]
        assert not mem.search(query, "u", 2, replace(CORE, candidate_limit=1))
        assert not mem.search(query, "u", 2, SearchPolicy())
        assert not mem.search(query, "v", 2)


def test_exclusion_after_recheck(tmp_path: Path) -> None:
    """02 收窄授权范围后，即使原件仍在本地，也不能被额外通道带回。"""
    original = ReadFrame.narrow
    with closing(CodingMemory(tmp_path / "db", policy=FULL)) as mem:
        add(mem, "role", ROLE)
        add(mem, "grant", GRANT)
        full = mem.search(ASK, "u", 2)
        assert bodies(full) == [ROLE, GRANT]

        def exclude(frame: ReadFrame, candidates: object) -> None:
            from dmsa.memory.kernel.support_recheck import CandidateSet

            assert isinstance(candidates, CandidateSet)
            original(frame, candidates)
            frame.excluded.add(full[1].id)

        with patch.object(ReadFrame, "narrow", exclude):
            assert not mem.search(ASK, "u", 2)


def test_disabled_and_unrelated() -> None:
    """单开及默认策略不接管，与记忆无关的代码检索也不进入语义选择。"""
    for policy in [SearchPolicy(), SearchPolicy(scope_revision=1), SearchPolicy(support_state=1)]:
        assert not rules(policy, ASK, None)
    assert not rules(FULL, "traceback in lib/a.py:50", None)


def test_no_short_topic_guess(tmp_path: Path) -> None:
    """允许留空时不能仅凭一个共用动词，把另一个场景充作答案。"""
    with closing(CodingMemory(tmp_path / "db", policy=CORE)) as mem:
        add(mem, "a", "出库时由仓管点收。")
        assert not mem.search("只取验货时的点收部门，无记录留空。", "u", 1)


def test_known_future_change(tmp_path: Path) -> None:
    """已经登记的新任命在生效日之前不能遮住旧负责人。"""
    question = "展会负责人是谁？"
    old, new = "展会负责人是程姐。", "从2098年3月1日起展会负责人换为叶主任。"
    with closing(CodingMemory(tmp_path / "db", policy=FULL)) as mem, client(mem) as http:
        http_add(http, "old", old)
        http_add(http, "new", new)
        assert http_find(http, question) == [old]
        assert http_find(http, question, valid_at="2098-02-28") == [old]
        assert http_find(http, question, valid_at="2098-03-01") == [new]
        assert http_find(http, question, valid_at="2098-03-02", known_at_revision=1) == [old]


def test_unreadable_change_cannot_authorize(tmp_path: Path) -> None:
    """不能跳过多行撤回或超出窗口的历史，再拿旧证据交付现行授权。"""
    with closing(CodingMemory(tmp_path / "db", policy=FULL)) as mem:
        add(mem, "role", ROLE)
        add(mem, "grant", GRANT)
        assert not mem.search(ASK, "u", 2, replace(FULL, candidate_limit=1))
        add(mem, "change", "Staff updates\nI am no longer an auditor.")
        assert not mem.search(ASK, "u", 2)
        assert not mem.search(ASK, "other", 2)
