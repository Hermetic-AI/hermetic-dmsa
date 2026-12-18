"""显式对象、组装两条与整条引用的端到端回归。"""

from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel.scoped_answer import decide
from tests.support_state_support import add, bodies, client, http_add, http_find

CORE = SearchPolicy(scope_revision=1, support_state=1)
FULL = replace(CORE, recheck=1, evidence_sets=1, source_span=1)
POLICIES = [CORE, replace(CORE, recheck=1), replace(CORE, evidence_sets=1), FULL]


@pytest.mark.parametrize("policy", POLICIES)
def test_quoted_record(tmp_path: Path, policy: SearchPolicy) -> None:
    """标题、正文和末句须同时在场，查旧版本时不带入新记录。"""
    question = "请逐字给出枫林社《骑行须知》整条原文，含标题和末尾限制。"
    line = "枫林社《骑行须知》在湖边领车。必须戴头盔。只限园内使用。"
    with closing(CodingMemory(tmp_path / "test", policy=policy)) as mem, client(mem) as http:
        http_add(http, "r", line)
        http_add(http, "r2", "枫林社《跑步须知》自备饮水。下雨取消。")
        http_add(http, "r3", "另一社《骑行须知》凭押金拿钥匙。")
        assert http_find(http, question, top_k=3) == [line]
        assert http_find(http, question, known_at_revision=1) == [line]
        assert not mem.search(question, "u", 3, replace(policy, max_chars=len(line) - 1))


@pytest.mark.parametrize("policy", POLICIES)
def test_interleaved_group(tmp_path: Path, policy: SearchPolicy) -> None:
    """另一个班也有两条要求，不能交叉组合。"""
    question = "请摘录文化宫摄影组的集合地点和强制要求两条原文，只要这组。"
    first = "文化宫摄影组在枫树下集合。"
    second = "文化宫要求摄影组必须带电池。"
    with closing(CodingMemory(tmp_path / "test", policy=policy)) as mem:
        for i, text in enumerate(
            ["文化宫写作组在门厅集合。", second, "文化宫要求写作组必须带笔。", first]
        ):
            add(mem, str(i), text)
        assert set(bodies(mem.search(question, "u", 4))) == {first, second}
        assert not mem.search(question, "u", 1)


@pytest.mark.parametrize("policy", POLICIES)
def test_per_unit(tmp_path: Path, policy: SearchPolicy) -> None:
    """不把同数额的其他计量口径当作所问属性。"""
    question = "At Bright Farm, what is the water quota per tree? Include the unit."
    answer = "Bright Farm sets the water quota per tree at 35 L."
    other = "Bright Farm sets the water quota per field at 35 barrels."
    with closing(CodingMemory(tmp_path / "test", policy=policy)) as mem:
        add(mem, "a", other)
        add(mem, "b", answer)
        assert bodies(mem.search(question, "u", 2)) == [answer]


def test_conflict_and_nonliteral() -> None:
    """作用域冲突、非精确条件、多解、关联式排除都要退回原流程。"""
    question = "Quote the complete Oak Studio pickup rule for members, including its audience."
    right = "Oak Studio has pickup for members only."
    assert decide(question, {"a": right}) == ("a",)
    assert (
        decide(question, {"a": right, "b": "Oak Studio sets pickup for members by appointment."})
        is None
    )
    for wrong in [
        "Oak Studio has pickup for non-members.",
        "Oak Studio has pickup except for members.",
        "Oak Studio pickup for members is pending.",
    ]:
        assert decide(question, {"x": wrong}) is None
    assert decide(question, {"a": right}, day="2032-10-01") is None


def test_guard_does_not_invent_city(tmp_path: Path) -> None:
    """只引用和只用不产生虚构的城市条件。"""
    question = "请只引用园区访客的接待室规定全文，保留适用对象。"
    right = "园区接待室按身份分配，访客只用南厅。"
    with closing(CodingMemory(tmp_path / "test", policy=FULL)) as mem:
        add(mem, "r", right)
        add(mem, "d", "园区接待室按身份分配，员工只用西厅。")
        assert bodies(mem.search(question, "u", 2)) == [right]
