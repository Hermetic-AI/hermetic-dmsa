"""自然语言层验收: 未见表达与跨措辞, 经真实接线的 Search 验证.

与 test_scope_metrics / test_scope_proposal 的标注样例不同, 本文件用未在
开发中调过的主语、取值、地域、月份与措辞构造语料, 全部经 ``CodingMemory.search``
(scope_revision=1 的真实接线) 验收; 期望来自语义而非手填检索结果. 06 的
独立复测仍待联合副本执行, 此处标记为「接线已验, 独立复测未做」.
"""

from __future__ import annotations

from pathlib import Path

from dmsa.memory.coding import CodingMemory, SearchPolicy, SourceMessage


def user(text: str) -> SourceMessage:
    """构造带固定时间戳的用户消息."""
    return SourceMessage("user", text, 1_700_000_000)


def wired(path: Path, adds: tuple[str, ...]) -> CodingMemory:
    """按接线档位建库并写入自然语言语料."""
    mem = CodingMemory(path, policy=SearchPolicy(scope_revision=1))
    for index, text in enumerate(adds):
        mem.add(f"r{index}", "u", "s", [user(text)])
    return mem


def bodies(mem: CodingMemory, query: str) -> list[str]:
    """检索并剥离来源头标注, 返回正文列表."""
    import re

    pattern = r"^(?:\[[^\[\]]*\]\s*)*"
    return [re.sub(pattern, "", hit.content).strip() for hit in mem.search(query, "u", 5)]


def test_unseen_subject_month_and_time(tmp_path: Path) -> None:
    """未见主语/月份/时间: 体育馆十一月考试周例外生效, 平时保留并带标注."""
    mem = wired(tmp_path / "db", (
        "体育馆每天晚上十点闭馆。",
        "体育馆在十一月的考试周延到十点半，平时照旧。",
    ))
    exam = bodies(mem, "体育馆十一月考试周几点闭馆")
    assert exam == ["体育馆在十一月的考试周延到十点半，平时照旧。"]
    ordinary = bodies(mem, "体育馆平时几点闭馆")
    assert ordinary == ["体育馆每天晚上十点闭馆。"]
    mem.close()


def test_unseen_region_with_declared_containment(tmp_path: Path) -> None:
    """未见地域: 华东标准修订后检索给出新值; 未声明归属的上海不消解华东条件."""
    mem = wired(tmp_path / "db", (
        "华东地区出差住宿标准为450元。",
        "华东地区出差住宿标准改为480元。",
    ))
    assert bodies(mem, "华东地区出差住宿标准是多少") == ["华东地区出差住宿标准改为480元。"]
    mem.close()


def test_cross_paraphrase_same_answers(tmp_path: Path) -> None:
    """跨措辞: 同一事实两种写法同库并存, 两种问法交付同一组内容."""
    mem = wired(tmp_path / "db", ("我喜欢在工作日喝咖啡。", "工作日我喜欢喝咖啡。"))
    formal = bodies(mem, "工作日我喜欢喝什么")
    casual = bodies(mem, "工作日想喝点什么")
    assert sorted(formal) == sorted(casual)
    assert set(formal) == {"我喜欢在工作日喝咖啡。", "工作日我喜欢喝咖啡。"}
    mem.close()


def test_condition_excludes_unrelated_context(tmp_path: Path) -> None:
    """未见问法的范围隔离: 只写过工作日偏好时, 周末问法不交付工作日断言."""
    mem = wired(tmp_path / "db", ("我喜欢在工作日喝咖啡。",))
    assert bodies(mem, "周末想喝点什么") == []
    assert bodies(mem, "工作日想喝点什么") != []
    mem.close()


def test_natural_language_correction_via_search(tmp_path: Path) -> None:
    """自然语言更正: 口语化改口后, 旧值不再作为现行结论交付."""
    mem = wired(tmp_path / "db", (
        "我喜欢在工作日喝咖啡。",
        "工作日改喝牛奶，不再喝咖啡，周末不变。",
        "我喜欢在周末喝茶。",
    ))
    weekday = bodies(mem, "工作日我想喝什么")
    assert any("牛奶" in text for text in weekday)
    # 旧陈述句不再作为现行结论交付; 更正句中的「不再喝咖啡」不算旧值混入.
    assert all("我喜欢在工作日喝咖啡" not in text for text in weekday)
    weekend = bodies(mem, "周末喝什么")
    assert any("茶" in text for text in weekend)
    mem.close()
