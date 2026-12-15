"""03 第二阶段: 影子模式的隔离与安全约束测试.

影子路径只评估提案, 不改变正式结果: 关闭时不解析回包、不建任务、不出站; 开启时
只产出隔离记录; 撤权、回包过期与版本落后都不消费旧建议。
"""

from __future__ import annotations

import json
from pathlib import Path

from dmsa.memory.kernel.evidence_models import EvidenceBudget, EvidenceCandidate, FacetSpec
from dmsa.memory.kernel.evidence_proposal import (
    VERDICT_DISCARD,
    VERDICT_REJECT,
    VERDICT_SHADOW_ONLY,
)
from dmsa.memory.kernel.evidence_sets import select_sets
from dmsa.memory.kernel.evidence_shadow import (
    SHADOW_OFF,
    SHADOW_ON,
    counters,
    run_shadow,
)

FIXTURES = (
    Path(__file__).resolve().parent.parent
    / "docs"
    / "note"
    / "1214创新方向"
    / "design"
    / "proposal-fixtures.json"
)

# 夹具的查询语义: 适用关系与金额两环。
SPECS = (
    FacetSpec("scope", keywords=("北京",), label="适用关系"),
    FacetSpec("amount", keywords=("650",), label="金额"),
)


def _valid_case() -> tuple[dict[str, object], list[EvidenceCandidate]]:
    """取出固定夹具的正常情形与候选."""
    payload = json.loads(FIXTURES.read_text(encoding="utf-8"))
    case = next(item for item in payload["cases"] if item.get("direction") == "03")
    check = next(item for item in case["checks"] if item["case"] == "valid")
    records = case["model_input"]["candidates"]
    candidates = [
        EvidenceCandidate(
            id=str(record["id"]),
            text=str(record["text"]),
            source=str(record.get("root", "")),
        )
        for record in records
    ]
    return check, candidates


def test_shadow_off_does_not_parse_or_record() -> None:
    """默认关闭: 不解析回包、不产生记录, 计数保持为零."""
    before = counters()
    record = run_shadow(
        {"groups": [["A"]]},
        candidates=(),
        formal_order=("D",),
        formal_text="正文",
        mode=SHADOW_OFF,
        case="off",
    )
    assert record.verdict == "off"
    assert record.applied is False
    assert counters()["parsed"] == before["parsed"]
    assert counters()["recorded"] == before["recorded"]
    assert counters()["model_calls"] == 0


def test_shadow_records_but_never_applies() -> None:
    """影子模式: 只产出隔离记录, 正式顺序与正文原样带回, applied 恒为 False."""
    check, candidates = _valid_case()
    record = run_shadow(
        check["mock"],
        candidates=candidates,
        formal_order=("A", "B"),
        formal_text="正式正文",
        submitted_revision=check["submitted_revision"],
        current_revision=check["current_revision"],
        mode=SHADOW_ON,
        case="valid",
    )
    assert record.verdict == VERDICT_SHADOW_ONLY
    assert record.applied is False
    assert record.formal_order == ("A", "B")
    assert record.formal_text == "正式正文"
    assert record.would_add == ("D", "E")
    assert counters()["model_calls"] == 0


def test_shadow_drops_stale_expired_and_revoked_proposals() -> None:
    """撤权、回包过期与版本落后都不消费旧建议."""
    candidates = [
        EvidenceCandidate(id="A", text="差旅乙表第 2 版上限 650 元。", source="a"),
        EvidenceCandidate(id="B", text="差旅乙表第 2 版适用于北京。", source="b"),
    ]
    payload = {"groups": [["A", "B"]]}
    revoked = run_shadow(
        payload,
        candidates=candidates,
        formal_order=(),
        formal_text="",
        mode=SHADOW_ON,
        authorized=False,
    )
    assert revoked.verdict == VERDICT_REJECT
    expired = run_shadow(
        payload,
        candidates=candidates,
        formal_order=(),
        formal_text="",
        mode=SHADOW_ON,
        expired=True,
    )
    assert expired.verdict == VERDICT_DISCARD
    stale = run_shadow(
        payload,
        candidates=candidates,
        formal_order=(),
        formal_text="",
        submitted_revision=2,
        current_revision=3,
        mode=SHADOW_ON,
    )
    assert stale.verdict == VERDICT_DISCARD


def test_off_and_shadow_produce_identical_formal_result() -> None:
    """影子与关闭的正式可见证据完全一致: 顺序、正文、覆盖都不变."""
    check, candidates = _valid_case()
    budget = EvidenceBudget(char_budget=4000, token_budget=2000, max_items=20)
    off_plan = select_sets(candidates, specs=SPECS, budget=budget)
    shadow_plan = select_sets(candidates, specs=SPECS, budget=budget)
    run_shadow(
        check["mock"],
        candidates=candidates,
        formal_order=off_plan.order,
        formal_text=off_plan.rendered,
        submitted_revision=check["submitted_revision"],
        current_revision=check["current_revision"],
        mode=SHADOW_OFF,
        case="off",
    )
    record = run_shadow(
        check["mock"],
        candidates=candidates,
        formal_order=shadow_plan.order,
        formal_text=shadow_plan.rendered,
        submitted_revision=check["submitted_revision"],
        current_revision=check["current_revision"],
        mode=SHADOW_ON,
        case="shadow",
    )
    assert off_plan.order == shadow_plan.order
    assert off_plan.rendered == shadow_plan.rendered
    assert off_plan.covered_facets == shadow_plan.covered_facets
    assert record.formal_order == shadow_plan.order
    assert record.formal_text == shadow_plan.rendered
    assert record.applied is False


def test_shadow_malformed_payload_is_rejected_not_raised() -> None:
    """坏回包在影子路径里也不应抛出, 只记拒绝."""
    record = run_shadow(
        {"groups": [["Z"]]},
        candidates=[EvidenceCandidate(id="A", text="甲", source="a")],
        formal_order=("A",),
        formal_text="正文",
        mode=SHADOW_ON,
    )
    assert record.verdict == VERDICT_REJECT
    assert record.applied is False
