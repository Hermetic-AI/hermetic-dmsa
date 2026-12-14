"""七开关可触发先验的测试（方案 §2.2: 对照预检的真实可触发数）.

用真实 CodingMemory 构造各开关的数据能力, 逐谓词验证真/假两态;
并验证未知开关拒绝与 scope 折算。关系边 / 代码锚点两个谓词各自只看
自己那张表, 断言同时核对表内容, 结论不是空转。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.coding.switch_eligibility import eligibility_for
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.ids import scope_key

PATCH = (
    "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1,3 +1,3 @@\n"
    " def read_cached():\n-    ttl = 5\n+    ttl = 300\n"
)
PASS_LINE = "tests/test_cache.py::test_ttl_expiry PASSED\n"
OBS_LINE = "metric=price cache=on expected=100 actual=100"
PROSE = "团队约定是提交前先跑一遍全量测试。"
IMPORT_ONLY = "```python\nimport json\n```\n"
# (开关名, 该开关谓词只读的那张表)
CODE_STRUCTURE_SWITCHES = [
    ("relation_window", "code_relations"),
    ("applicability", "code_anchors"),
]


class Case:
    """回放案例桩: user_id 支持 #repo 子域."""

    def __init__(self, user_id: str = "u", query: str = "cache bug", repo: str = "") -> None:
        self.user_id = f"{user_id}#{repo}" if repo else user_id
        self.query = query


def seeded_memory(
    tmp_path: Path,
    label: str,
    *,
    two_requests: bool = False,
    with_observations: bool = True,
    repo: str = "",
) -> CodingMemory:
    """构造带经验卡+验证证据+观测行的记忆; 各维度独立可控."""
    mem = CodingMemory(
        tmp_path / f"elig-{label}.sqlite", policy=SearchPolicy(diagnostic_weight=1)
    )
    mem.add(
        "r1",
        "u",
        "s1",
        [
            SourceMessage("user", "src/cache.py 的过期时间写死了。"),
            SourceMessage("assistant", PATCH),
        ],
        repo=repo,
    )
    if two_requests:
        mem.add(
            "r2",
            "u",
            "s1",
            [SourceMessage("tool", PASS_LINE)],
            repo=repo,
        )
    if with_observations:
        mem.add(
            "r3",
            "u",
            "s2",
            [SourceMessage("tool", OBS_LINE)],
            repo=repo,
        )
    return mem


def test_verification_weight_needs_validation_evidence(tmp_path: Path) -> None:
    """verification_weight: 有验证字段证据才可触发."""
    predicate = eligibility_for("verification_weight")
    with_both = seeded_memory(tmp_path, "both", two_requests=True)
    assert predicate(with_both, Case())
    with_both.close()
    without = seeded_memory(tmp_path, "single", two_requests=False)
    assert not predicate(without, Case())
    without.close()


def test_history_chain_needs_multiple_requests(tmp_path: Path) -> None:
    """history_chain: 单请求语料没有链可扩展."""
    predicate = eligibility_for("history_chain")
    multi = seeded_memory(tmp_path, "multi", two_requests=True, with_observations=False)
    assert predicate(multi, Case())
    multi.close()
    single = seeded_memory(tmp_path, "one", with_observations=False)
    assert not predicate(single, Case())
    single.close()


def test_observation_weight_needs_observations(tmp_path: Path) -> None:
    """observation_weight: 有观测状态行才可触发."""
    predicate = eligibility_for("observation_weight")
    mem = seeded_memory(tmp_path, "obs")
    assert predicate(mem, Case())
    mem.close()


def test_slot_packing_needs_bug_query_and_episodes(tmp_path: Path) -> None:
    """slot_packing: 症状型查询 + 存在经验卡才可触发."""
    predicate = eligibility_for("slot_packing")
    mem = seeded_memory(tmp_path, "slot", two_requests=True)
    assert predicate(mem, Case(query="cache bug in src/cache.py"))
    assert not predicate(mem, Case(query="where does alice live"))  # 非症状型查询
    mem.close()


def test_lineage_needs_superseded_edge(tmp_path: Path) -> None:
    """lineage_window: 同条件失败+修复产生取代边后才可触发."""
    predicate = eligibility_for("lineage_window")
    without = seeded_memory(tmp_path, "lin0")
    assert not predicate(without, Case())
    without.close()
    mem = CodingMemory(tmp_path / "lin1.sqlite", policy=SearchPolicy(diagnostic_weight=1))
    mem.add("r1", "u", "s", [
        SourceMessage("user", "src/cache.py 的过期时间写死了。"),
        SourceMessage("assistant", PATCH),
        SourceMessage("tool", PASS_LINE),
    ])
    mem.add("r2", "u", "s", [
        SourceMessage("tool", "tests/test_cache.py::test_ttl_expiry FAILED"),
        SourceMessage("assistant", PATCH),
        SourceMessage("tool", PASS_LINE),
    ])
    assert predicate(mem, Case())
    mem.close()


def test_scope_partition_selects_subdomain(tmp_path: Path) -> None:
    """边界条件: user#repo 子域的谓词只看该子域的语料."""
    mem = CodingMemory(tmp_path / "scope.sqlite", policy=SearchPolicy(diagnostic_weight=1))
    mem.add("r1", "u", "s1", [
        SourceMessage("user", "src/cache.py 的过期时间写死了。"),
        SourceMessage("assistant", PATCH),
        SourceMessage("tool", PASS_LINE),
    ], repo="cache")
    predicate = eligibility_for("verification_weight")
    assert predicate(mem, Case(repo="cache"))
    other = Case(repo="theme")
    assert not predicate(mem, other)
    mem.close()


def _rows(memory: CodingMemory, table: str, case: Case) -> int:
    """该案例 scope 下指定表的行数, 用来核对谓词结论与表内容一致."""
    user, _, repo = case.user_id.partition("#")
    row = memory.store.db.execute(
        f"SELECT COUNT(*) FROM {table} WHERE user_id=?", (scope_key(user, repo),)
    ).fetchone()
    return int(row[0])


@pytest.mark.parametrize(("name", "table"), CODE_STRUCTURE_SWITCHES)
def test_code_structure_predicate_true_with_patch_corpus(
    tmp_path: Path, name: str, table: str
) -> None:
    """relation_window / applicability: 补丁语料带文件路径与符号, 两张表都有行."""
    predicate = eligibility_for(name)
    mem = seeded_memory(tmp_path, f"true-{name}", two_requests=True)
    assert _rows(mem, table, Case()) > 0
    assert predicate(mem, Case())
    mem.close()


@pytest.mark.parametrize(("name", "table"), CODE_STRUCTURE_SWITCHES)
def test_code_structure_predicate_false_without_code(
    tmp_path: Path, name: str, table: str
) -> None:
    """纯自然语言语料既无锚点也无关系边, 两个开关都无从触发."""
    predicate = eligibility_for(name)
    mem = CodingMemory(tmp_path / f"prose-{name}.sqlite", policy=SearchPolicy(diagnostic_weight=1))
    mem.add(
        "r1",
        "u",
        "s1",
        [SourceMessage("user", PROSE), SourceMessage("assistant", "收到，提交前会跑全量测试。")],
    )
    assert _rows(mem, table, Case()) == 0
    assert not predicate(mem, Case())
    mem.close()


@pytest.mark.parametrize(("name", "table"), CODE_STRUCTURE_SWITCHES)
def test_code_structure_predicate_scoped_to_subdomain(
    tmp_path: Path, name: str, table: str
) -> None:
    """边界条件: 行只写在 user#cache 子域时, 别的子域看不到也不可触发."""
    predicate = eligibility_for(name)
    mem = seeded_memory(tmp_path, f"sub-{name}", repo="cache")
    assert _rows(mem, table, Case(repo="cache")) > 0
    assert _rows(mem, table, Case(repo="theme")) == 0
    assert predicate(mem, Case(repo="cache"))
    assert not predicate(mem, Case(repo="theme"))
    mem.close()


def test_relation_and_applicability_predicates_are_distinct(tmp_path: Path) -> None:
    """只有 import 的代码块产生关系边但不产生锚点: 两个谓词不是同一个判断."""
    mem = CodingMemory(tmp_path / "import-only.sqlite", policy=SearchPolicy(diagnostic_weight=1))
    mem.add("r1", "u", "s1", [SourceMessage("assistant", IMPORT_ONLY)])
    case = Case()
    assert _rows(mem, "code_relations", case) > 0
    assert _rows(mem, "code_anchors", case) == 0
    assert eligibility_for("relation_window")(mem, case)
    assert not eligibility_for("applicability")(mem, case)
    mem.close()


def test_unknown_switch_rejected() -> None:
    """异常路径: 不在臂表里的开关名拒绝."""
    with pytest.raises(ValueError, match="unknown switch"):
        eligibility_for("nope")
