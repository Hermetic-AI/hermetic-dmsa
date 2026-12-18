"""公开反例的断言提取和原始闸门回归，不改装包、授权或候选。"""

from contextlib import closing

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.adapters.claim_patterns import extract_guards, extract_relation, extract_subject
from dmsa.memory.coding.ids import scope_key
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_revision import query_context


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("support", [0, 1])
@pytest.mark.parametrize(
    ("first", "second", "query"),
    [
        ("设备借用要实验主管签字。", "设备借用归还到器材北库。", "设备借用需谁签字、归还到哪？"),
        (
            "仅限通宵班，夜班餐补上限为65元。",
            "日班餐补封顶56元。",
            "只摘录夜班餐补的适用限制和上限。",
        ),
        ("器具租用需要凭证。", "器具租用归还在前台。", "器具租用需要什么凭证？"),
    ],
)
def test_no_spurious_drop(first: str, second: str, query: str, support: int, reverse: bool) -> None:
    """两项独立条件不得互相撤销，查询指令不得造成条件冲突。"""
    policy = SearchPolicy(scope_revision=1, support_state=support)
    with closing(CodingMemory(":memory:", policy=policy)) as mem:
        rows = (second, first) if reverse else (first, second)
        for i, text in enumerate(rows):
            mem.add(str(i), "member", "s", [SourceMessage("user", text)], repo="studio")
        db = mem.store.db
        ids = [r[0] for r in db.execute("SELECT id FROM chunks")]
        assert len(ids) == 2
        assert not db.execute("SELECT 1 FROM scope_overrides").fetchone()
        assert not db.execute("SELECT 1 FROM fact_status_events").fetchone()
        gate = policy_gate(db, scope_key("member", "studio"), ids, policy=policy, query=query)
        assert not gate.dropped
        assert not gate.rewrites


def test_positive_guards() -> None:
    """保留明确偏好、城市范围和不同班次之间的限制。"""
    assert extract_relation("我用钢笔") == "preference"
    assert extract_subject("我用钢笔") == "我"
    assert extract_relation("工作日改用铅笔") == "preference"
    assert query_context("只摘录仅限南京5月") == (("city", "南京"), ("month", "05"))
    assert extract_guards("仅限早班", month_from_date=False)[0] == (("shift", "早班"),)
    assert query_context("仅查通行证范围") == ()
    assert query_context("只查华东地区住宿上限") == (("region", "华东"),)


def test_exclusive_shifts() -> None:
    """指定相斥班次时原闸门仍应过滤。"""
    with closing(CodingMemory(":memory:")) as mem:
        mem.add("a", "u", "s", [SourceMessage("user", "仅限晚班，餐补上限为35元。")])
        db = mem.store.db
        cid = db.execute("SELECT id FROM chunks").fetchone()[0]
        gate = policy_gate(
            db,
            "u",
            [cid],
            policy=SearchPolicy(scope_revision=1, support_state=1),
            query="仅限早班，餐补上限是多少？",
        )
        assert gate.dropped == {cid}
