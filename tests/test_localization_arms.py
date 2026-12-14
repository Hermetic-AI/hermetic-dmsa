"""位置补读四组的测试（goal 提示词 P0-E）.

验收: 不接任何默认路径（只是纯函数）; 确定性自检通过; 旧版本的位置线索必须回到
当前版本解析（已展示 / 缺失 / 预算外各有去向）; 人工位置参考组没有标注时如实
返回 ``unlabeled``。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from benchmarks.coding.localization_arms import (
    ALL_ARMS,
    REFERENCE_ARM,
    evidence_targets,
    localize,
    old_fix_text,
    term_candidates,
)
from benchmarks.coding.localization_metrics import (
    GUARD,
    LOAD,
    CharTokenizer,
    _fixture,
    candidates,
    coverage,
    first_hit_ms,
    selfcheck,
    unrelated_edits,
)
from benchmarks.coding.pilot_arms import PilotError


def package(tmp_path: Path) -> tuple[Path, str, str, str]:
    """合成小包与其题面、两条旧修法证据。"""
    query, fix, guard = _fixture(tmp_path)
    return tmp_path, query, fix, guard


def test_selfcheck_passes() -> None:
    """正常路径: 确定性自检全部成立。"""
    report = selfcheck()
    assert report["ok"]
    assert all(report[arm]["deterministic"] for arm in ALL_ARMS)


def test_history_pointer_resolves_old_line_clue_in_current_version(tmp_path: Path) -> None:
    """正常路径: 旧修法的 (路径, 符号) 线索回到当前检出解析成补读, 不按旧行号硬读。"""
    root, query, fix, _ = package(tmp_path)
    supply = localize("history_pointer", root, "demo", query, fix, CharTokenizer())
    assert [(item.path, item.symbol) for item in supply.reads] == [LOAD]
    assert supply.audit["demo/core.py::load"] == "delivered"
    assert supply.tokens > 0


def test_already_shown_and_missing_targets_are_audited_not_read(tmp_path: Path) -> None:
    """边界条件: 已展示的目标不再补读; 当前版本没有的符号记 missing。"""
    root, query, fix, _ = package(tmp_path)
    evidence = fix + fix.replace("demo/core.py", "demo/gone.py").replace(
        "def load(key):", "def vanished(key):"
    )
    supply = localize("history_pointer", root, "demo", query, evidence, CharTokenizer())
    assert supply.audit["demo/gone.py::vanished"] == "missing"


def test_disagreement_reads_both_sources_when_they_point_apart(tmp_path: Path) -> None:
    """正常路径: 历史所指与词汇所指不同 → 两处各读一段; 一致时只读一处。"""
    root, query, fix, guard = package(tmp_path)
    apart = localize("explanation_disagreement", root, "demo", query, guard, CharTokenizer())
    assert len(apart.reads) == 2
    assert (
        len(localize("explanation_disagreement", root, "demo", query, fix, CharTokenizer()).reads)
        == 1
    )


def test_old_fix_text_reads_no_source_and_respects_budget(tmp_path: Path) -> None:
    """正常路径: 只给旧修法文本 —— 不读当前源码, 文本截到预算。"""
    text, size = old_fix_text("[request=a]\n+++ b/x.py\n@@ -1,2 +1,2 @@\n-a\n+b\n", CharTokenizer())
    assert text.startswith("+++ b/x.py")
    assert size == len(text) // 4
    supply = localize(
        "old_fix_text", tmp_path, "demo", "q", "[request=a]\n+++ b/x.py\n", CharTokenizer()
    )
    assert supply.reads == ()
    assert supply.text


def test_human_reference_needs_human_labels(tmp_path: Path) -> None:
    """边界条件: 没有人工标注时如实返回 unlabeled, 不自己挑位置; 有标注才读。"""
    root, query, fix, _ = package(tmp_path)
    bare = localize(REFERENCE_ARM, root, "demo", query, fix, CharTokenizer())
    assert bare.reads == ()
    assert bare.audit["status"] == "unlabeled"
    labeled = localize(REFERENCE_ARM, root, "demo", query, fix, CharTokenizer(), labels=[GUARD])
    assert [(item.path, item.symbol) for item in labeled.reads] == [GUARD]


def test_unknown_arm_rejected() -> None:
    """异常路径: 未登记的臂名直接拒绝。"""
    with pytest.raises(PilotError, match="unknown localization arm"):
        localize("vibes", Path("."), "demo", "q", "", CharTokenizer())


def test_coverage_and_unrelated_edits_and_first_hit() -> None:
    """正常 / 边界: 覆盖率按可编辑范围算; 无关编辑量按参考行外计; 没命中时耗时为 None。"""
    read = SimpleNamespace(path="a.py", first=3, lines=("x", "y"))
    reference = {"a.py": {2, 3, 4}, "b.py": {9}}
    report = coverage([read], {"a.py": {1, 2}}, reference)
    assert report["covered_lines"] == 3
    assert report["coverage_ratio"] == 0.75
    assert report["reference_expressible"] is False
    assert coverage([], {}, {})["coverage_ratio"] is None
    edits = unrelated_edits([{"path": "a.py", "first": 2, "last": 5}], reference)
    assert edits["related_lines"] == 3
    assert edits["unrelated_lines"] == 1
    assert unrelated_edits([], reference)["unrelated_ratio"] is None
    assert first_hit_ms([{"path": "a.py", "first": 6, "last": 7, "ms": 3}], reference) is None
    assert (
        first_hit_ms(
            [
                {"path": "a.py", "first": 6, "last": 7, "ms": 3},
                {"path": "a.py", "first": 4, "last": 4, "ms": 9},
            ],
            reference,
        )
        == 9
    )


def test_targets_and_candidates_come_from_evidence_and_terms(tmp_path: Path) -> None:
    """正常 / 边界: 位置线索从证据块解析; 候选合并两种来源并去重; 无线索时为空。"""
    root, query, fix, guard = package(tmp_path)
    assert evidence_targets("") == []
    assert evidence_targets(fix + guard) == [LOAD, GUARD]
    files = {
        p.relative_to(root).as_posix(): p.read_text("utf8") for p in (root / "demo").glob("*.py")
    }
    found = candidates(files, "nothing matches here zzz", fix)
    assert [row["symbol"] for row in found] == ["load"]
    assert term_candidates(files, "zzz qqq") == []
    assert term_candidates(files, query)[0] == LOAD
