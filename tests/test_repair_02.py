"""首轮编号指针和原件的交接，不把排序收益计成补查。"""

from pathlib import Path
from unittest.mock import patch

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_recheck import DeliveryLimits, recheck_stage
from tests.support_state_support import add, client, http_add, http_find
from tests.test_recheck_wiring import NO_FEATURES, chunk_of

LINK = "国内出差，报销额度详见修订 T8。"
ASK = "国内出差，报销额度是多少？"
RIGHT = "修订 T8：国内出差上限改为610元。"
WRONG = "修订 T8：海外出差上限改为930元。"
POLICY = SearchPolicy(
    scope_revision=1,
    support_state=1,
    recheck=1,
    neighbor_window=0,
    dense_weight=0,
    max_tokens=128,
    max_chars=320,
)


@pytest.mark.parametrize("reverse", [False, True])
def test_http_region_both(tmp_path: Path, *, reverse: bool) -> None:
    """默认候选宽度，已有同域原件时免查，历史仍只交付指针。"""
    memory = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        with client(memory) as http:
            http_add(http, "a", LINK)
            for i, text in enumerate((WRONG, RIGHT) if reverse else (RIGHT, WRONG)):
                http_add(http, f"b{i}", text)
            for i in range(32):
                http_add(http, f"d{i}", f"国内出差附件归档说明，第{i}份文件由文控部门保管。")
            with patch.object(
                SqliteRecheckLookup, "read_batch", side_effect=AssertionError
            ) as batch:
                assert http_find(http, ASK, top_k=1) == [RIGHT]
                batch.assert_not_called()
            assert http_find(http, ASK, top_k=1, known_at_revision=1) == [LINK]
    finally:
        memory.close()


@pytest.mark.parametrize(
    ("rules", "winner"),
    [
        (["修订 V5：设备检修的上限改为680元。"], 0),
        (["修订 V5：设备的检修额度已调整为680元。"], 0),
        (["修订 V5：设备的租赁额度已调整为680元。"], None),
        (["修订 V5：上限改为670元。", "修订 V5：上限改为680元。"], None),
        (["修订 V5：商铺租金上限为990元。"], None),
        (["修订 V5：设备检修额度改为680元。", "修订 V5：商铺租金上限为990元。"], 0),
        (["修订 V5：上限改为680元。"] * 2, 0),
    ],
)
def test_first_pool(tmp_path: Path, rules: list[str], winner: int | None) -> None:
    """控制首轮集合。无解保留指针，真实原件不重读，重文不算多解。"""
    m = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        add(m, "p", "设备检修额度详见修订 V5。")
        p = chunk_of(m, "p")
        ids = []
        for i, rule in enumerate(rules):
            add(m, str(i), rule)
            ids.append(chunk_of(m, str(i)))
        result = recheck_stage(
            m.store,
            "u",
            "设备检修额度是多少？",
            {p: 1.0, **{cid: 0.5 - i / 10 for i, cid in enumerate(ids)}},
            NO_FEATURES,
            GateResult(),
            policy=POLICY,
            valid_at=None,
            known_rev=None,
            top_k=1,
        )
        assert result.report
        assert result.report.outcome.sql_count == 0
        assert not result.report.merge.added_ids
        if winner is None:
            assert set(result.ranks) == {p}
        else:
            assert p not in result.ranks
            assert ids[winner] in result.ranks
            assert all(rules[ids.index(i)] == rules[winner] for i in result.ranks)
    finally:
        m.close()


@pytest.mark.parametrize(
    "rule",
    [
        "修订 V5：设备检修的上限改为680元。",
        "修订 V5：设备的检修额度改为680元。",
        "修订 V5：设备检修的额度已调整为680元。",
    ],
)
def test_omitted_subject_particle(tmp_path: Path, rule: str) -> None:
    """省略语带结构助词时仍可正常沿编号补回。"""
    from tests.test_recheck_wiring import stage

    m = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        add(m, "p", "设备检修额度详见修订 V5。")
        add(m, "r", rule)
        result = stage(m, "设备检修额度是多少？", {chunk_of(m, "p"): 1.0}, POLICY)
        assert result.report.outcome.sql_count == 1
        assert result.report.merge.added_ids == (chunk_of(m, "r"),)
    finally:
        m.close()


def test_trimmed_source(tmp_path: Path) -> None:
    """闸门已收窄的正文不能因整段被改写而误删，也不能重新暴露被裁掉的行。"""
    memory = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        add(memory, "p", LINK)
        prefix = "旧条款已撤销，原限额为450元。\n"
        add(memory, "r", prefix + RIGHT)
        pointer, source = chunk_of(memory, "p"), chunk_of(memory, "r")
        result = recheck_stage(
            memory.store,
            "u",
            ASK,
            {pointer: 1.0, source: 0.5},
            NO_FEATURES,
            GateResult(rewrites={source: (len(prefix), len(prefix + RIGHT), RIGHT)}),
            policy=POLICY,
            valid_at=None,
            known_rev=None,
            top_k=1,
        )
        assert isinstance(result.extra_hits, DeliveryLimits)
        assert source not in result.extra_hits.excluded
        assert source in result.ranks
        assert result.report
        assert [i.text for i in result.report.merge.ordered if i.source_id == source] == [RIGHT]
        assert not result.report.merge.added_ids
    finally:
        memory.close()
