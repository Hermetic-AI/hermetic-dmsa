"""相反对判定可用性：判定式重算与语料统计。"""

import json

import pytest

from benchmarks.coding.contrast_availability import measure, recount, run
from dmsa.errors import DMSAError


def _group(members, **extra):
    group = {"check": "tests/test_a.py::test_x", "phase": "before_test", "members": members}
    group.update(extra)
    return group


def _member(card, state, patch):
    return {"card": card, "state": state, "patch_chunk": patch}


def _case(repo="pkg", groups=(), **selector):
    base = {
        "n_accepted_pairs": 0,
        "n_rejected_by_verdict_uniqueness": 0,
        "n_rejected_by_no_opposite_pair": 0,
        "groups": list(groups),
    }
    base.update(selector)
    return {"repo": repo, "task": "abcdef1234", "noise": "noisy", "arm": "exact", "selector": base}


def test_recount_accepts_an_opposite_pair():
    """正常路径：两个不同补丁给出不同判定时必须计为接受。"""
    group = _group(
        [_member("c1", "FAILED", "p1"), _member("c2", "PASSED", "p2")],
        n_distinct_patches=2,
        states=["FAILED", "PASSED"],
    )
    assert recount(group) == {
        "accepted": 2,
        "rejected_by_verdict_uniqueness": 0,
        "rejected_by_no_opposite_pair": 0,
    }


def test_recount_rejects_two_patches_with_the_same_state():
    """异常路径：两个补丁判定相同时不得产出，这正是公开语料的情形。"""
    group = _group(
        [_member("c1", "FAILED", "p1"), _member("c2", "FAILED", "p2")],
        n_distinct_patches=2,
        states=["FAILED"],
    )
    assert recount(group) == {
        "accepted": 0,
        "rejected_by_verdict_uniqueness": 0,
        "rejected_by_no_opposite_pair": 2,
    }


def test_recount_rejects_a_patch_with_two_verdicts():
    """异常路径：同一补丁在本组内判定不唯一时按判定唯一性拒绝。"""
    group = _group(
        [
            _member("c1", "FAILED", "p1"),
            _member("c2", "PASSED", "p1"),
            _member("c3", "PASSED", "p2"),
        ],
        n_distinct_patches=2,
        states=["FAILED", "PASSED"],
    )
    counts = recount(group)
    assert counts["rejected_by_verdict_uniqueness"] == 2
    assert counts["accepted"] == 0


def test_recount_skips_members_without_a_patch():
    """边界：没有补丁的卡不参与配对，计入判定唯一性拒绝。"""
    group = _group(
        [_member("c1", "FAILED", ""), _member("c2", "PASSED", "p2")],
        n_distinct_patches=1,
        states=["FAILED", "PASSED"],
    )
    counts = recount(group)
    assert counts["rejected_by_verdict_uniqueness"] == 1
    assert counts["rejected_by_no_opposite_pair"] == 1
    assert counts["accepted"] == 0


def test_measure_counts_contrast_available_groups():
    """正常路径：只有同时满足两个补丁与两种判定的组才算相反对可用。"""
    data = {
        "cases": [
            _case(
                groups=[
                    _group(
                        [_member("c1", "FAILED", "p1"), _member("c2", "PASSED", "p2")],
                        n_distinct_patches=2,
                        states=["FAILED", "PASSED"],
                    ),
                    _group(
                        [_member("c3", "FAILED", "p3"), _member("c4", "FAILED", "p4")],
                        n_distinct_patches=2,
                        states=["FAILED"],
                    ),
                ],
                n_accepted_pairs=2,
                n_rejected_by_no_opposite_pair=2,
            )
        ]
    }
    measured = measure(data)
    assert measured["totals"]["groups"] == 2
    assert measured["totals"]["groups_two_patches"] == 2
    assert measured["totals"]["groups_two_states"] == 1
    assert measured["totals"]["groups_contrast_available"] == 1
    assert measured["recount_matches_recorded"] is True
    assert measured["per_repo"]["pkg"]["contrast_available"] == 1


def test_measure_flags_a_mismatch_with_the_recorded_counts():
    """异常路径：重算与文件记录不一致时必须如实标记，不能悄悄通过。"""
    data = {
        "cases": [
            _case(
                groups=[
                    _group(
                        [_member("c1", "FAILED", "p1"), _member("c2", "FAILED", "p2")],
                        n_distinct_patches=2,
                        states=["FAILED"],
                    )
                ],
                n_accepted_pairs=5,
            )
        ]
    }
    measured = measure(data)
    assert measured["recount_matches_recorded"] is False
    assert measured["totals"]["groups_contrast_available"] == 0


def test_measure_handles_a_case_without_groups():
    """边界：没有组的用例不贡献计数，也不报错。"""
    measured = measure({"cases": [_case(groups=())]})
    assert measured["totals"]["groups"] == 0
    assert measured["recount_matches_recorded"] is True


def test_run_requires_at_least_one_source(tmp_path):
    """异常路径：没有诊断结果文件时必须报错。"""
    with pytest.raises(DMSAError):
        run(tmp_path / "out.json", [])


def test_run_writes_the_requirement_and_the_proof_pointer(tmp_path):
    """正常路径：结果文件必须写明产出条件与算法可产出的证据。"""
    source = tmp_path / "diag.json"
    source.write_text(json.dumps({"cases": [_case(groups=())]}), encoding="utf8")
    out = tmp_path / "out.json"
    payload = run(out, [source])
    written = json.loads(out.read_text("utf8"))
    assert "两个不同补丁且判定不同" in written["requirement"]
    proof = "test_opposite_observations_have_priority_only_for_bug_queries"
    assert proof in written["algorithm_proof"]
    assert written["sources"][0]["source"] == str(source)
    assert payload["sources"][0]["totals"]["groups"] == 0
