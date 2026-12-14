"""SEARCH/REPLACE 自由文本协议的正常、异常与边界行为测试。"""

from __future__ import annotations

import json

import pytest

from benchmarks.coding.search_replace import SearchReplace
from dmsa.memory import CodingMemoryValidationError


def _editor() -> SearchReplace:
    files = {"p.py": "def a():\n    return 1\n\ndef b():\n    return 2\n"}
    sources = {"p.py": "3|\n4|def b():\n5|    return 2\n"}
    return SearchReplace(files, sources)


def test_expand_matches_unique_shown_region() -> None:
    """正常路径：块唯一匹配展示行，翻译成标准行区间编辑。"""
    editor = _editor()
    response = (
        "<<<<<<< SEARCH\ndef b():\n    return 2\n=======\ndef b():\n    return 3\n"
        ">>>>>>> REPLACE\n"
    )
    expanded = json.loads(editor.expand(response))
    assert expanded["edits"] == [
        {"file": "p.py", "first": 4, "last": 5, "replacement": "def b():\n    return 3"}
    ]


def test_complete_detects_truncation() -> None:
    """边界：空回答算弃权完整；缺闭合标记算残缺。"""
    assert SearchReplace.complete("")
    assert SearchReplace.complete("   \n")
    assert SearchReplace.complete("<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE\n")
    assert not SearchReplace.complete("<<<<<<< SEARCH\nx\n=======\ny\n")
    assert not SearchReplace.complete("<<<<<<< SEARCH\nx\n")


def test_missing_split_or_nested_block_raises() -> None:
    """异常路径：块内再开块、缺分隔标记都抛校验错误。"""
    editor = _editor()
    with pytest.raises(CodingMemoryValidationError, match="incomplete"):
        editor.expand("<<<<<<< SEARCH\nx\n")
    with pytest.raises(CodingMemoryValidationError, match="nested"):
        editor.expand("<<<<<<< SEARCH\n<<<<<<< SEARCH\nx\n=======\ny\n>>>>>>> REPLACE\n")


def test_unshown_or_ambiguous_search_is_rejected() -> None:
    """异常路径：搜索文本不在展示面、或多处落位都拒绝。"""
    editor = _editor()
    with pytest.raises(CodingMemoryValidationError, match="not contiguous shown"):
        editor.expand("<<<<<<< SEARCH\ndef a():\n    return 1\n=======\nz\n>>>>>>> REPLACE\n")
    files = {"p.py": "x = 1\n" * 4, "q.py": "x = 1\n" * 4}
    sources = {"p.py": "1|x = 1\n2|x = 1\n", "q.py": "1|x = 1\n2|x = 1\n"}
    twin = SearchReplace(files, sources)
    with pytest.raises(CodingMemoryValidationError, match="more than one"):
        twin.expand("<<<<<<< SEARCH\nx = 1\n=======\ny = 2\n>>>>>>> REPLACE\n")


def test_empty_search_block_and_abstain() -> None:
    """边界：空搜索块拒绝；无块回答翻译成空编辑列表（弃权）。"""
    editor = _editor()
    with pytest.raises(CodingMemoryValidationError, match="empty search"):
        editor.expand("<<<<<<< SEARCH\n\n=======\ny\n>>>>>>> REPLACE\n")
    assert json.loads(editor.expand("no edit needed")) == {"edits": []}


def test_solve_roundtrip_with_search_replace(tmp_path, monkeypatch) -> None:
    """正常路径：solve 走自由文本协议，块编辑真实落盘。"""
    from benchmarks.coding import public_solver

    (tmp_path / "p.py").write_text("def a():\n    return 1\n", encoding="utf8")
    reply = (
        "<<<<<<< SEARCH\ndef a():\n    return 1\n=======\ndef a():\n    return 2\n"
        ">>>>>>> REPLACE\n"
    )
    monkeypatch.setattr(
        public_solver,
        "_generate",
        lambda *args, **kwargs: ("h", {"response": reply, "eval_count": 3, "prompt_eval_count": 1}),
    )
    row = public_solver.solve(
        tmp_path, "a", "", "", "m", tmp_path, repair=True, search_replace=True
    )
    assert row["edit_status"] == "edited"
    assert row["first_complete"] is True
    assert (tmp_path / "p.py").read_text("utf8") == "def a():\n    return 2\n"


def test_choose_one_edit_format_is_enforced(tmp_path) -> None:
    """异常路径：语句菜单与 SEARCH/REPLACE 不能同时开。"""
    from benchmarks.coding import public_solver
    from dmsa.memory import CodingMemoryValidationError as Raised

    (tmp_path / "p.py").write_text("def a():\n    return 1\n", encoding="utf8")
    with pytest.raises(Raised, match="choose one edit format"):
        public_solver.solve(
            tmp_path,
            "a",
            "",
            "",
            "m",
            tmp_path,
            repair=True,
            statement_edits=True,
            search_replace=True,
        )

