"""`benchmarks.coding.prompt_recovery` 与 `prompt_evidence_usage` 的纯解析测试。

只测不依赖 Ollama 的解析与判定逻辑；需要 tokenizer 的端到端路径不在此覆盖。
"""

from __future__ import annotations

import pytest

from benchmarks.coding.prompt_evidence_usage import classify
from benchmarks.coding.prompt_recovery import (
    clean_path,
    evidence_body,
    evidence_paths,
    hunk_span,
    parse_edits,
    parse_hunks,
    runs,
    shown_lines,
    split_prompt,
)

PROMPT = (
    "Make the requested Python change.\n"
    "Fix Pluck handling of empty data_key\n"
    'Source files:\n{"src/pkg/fields.py": "\\n10|def f():\\n11|    return 1\\n"}\n'
    "Additional current source (numbered):\n20|extra\n"
    "Prior memory (quoted observations):\n"
    "[path=a/src/pkg/fields.py b/src/pkg/fields.py]\n"
    "```diff path=src/pkg/fields.py\n"
    "@@ -10,2 +10,3 @@ def f():\n"
    "-    return 1\n"
    "/no_think"
)


def test_split_prompt_separates_source_supplement_and_evidence() -> None:
    parts = split_prompt(PROMPT)
    assert parts["source"].startswith('{"src/pkg/fields.py"')
    assert "Additional current source" not in parts["source"]
    assert parts["supplement"].startswith("20|extra")
    assert parts["evidence"].lstrip("\n").startswith("[path=")
    assert "/no_think" not in parts["evidence"]


def test_split_prompt_without_marker_returns_empty_evidence() -> None:
    parts = split_prompt("no marker here\n/no_think")
    assert parts["evidence"] == ""
    assert parts["source"] == ""


def test_shown_lines_reads_numbered_source() -> None:
    parts = split_prompt(PROMPT)
    assert shown_lines(parts["source"]) == {"src/pkg/fields.py": {10, 11}}


def test_shown_lines_tolerates_broken_source() -> None:
    assert shown_lines("{not json") == {}
    assert shown_lines("[1, 2]") == {}


def test_clean_path_strips_diff_prefixes_and_nodeids() -> None:
    assert clean_path("a/src/pkg/fields.py") == "src/pkg/fields.py"
    assert clean_path("tests/test_x.py::TestA::test_b") == "tests/test_x.py"


def test_parse_hunks_uses_diff_header_path() -> None:
    hunks = parse_hunks(split_prompt(PROMPT)["evidence"])
    assert hunks == [{"path": "src/pkg/fields.py", "old_start": 10, "old_count": 2}]
    assert hunk_span(hunks[0]) == {10, 11}


def test_parse_hunks_keeps_path_from_triple_dash_lines() -> None:
    evidence = "--- a/src/pkg/mod.py\n+++ b/src/pkg/mod.py\n@@ -5 +5 @@\n"
    assert parse_hunks(evidence) == [
        {"path": "src/pkg/mod.py", "old_start": 5, "old_count": 1}
    ]


def test_evidence_paths_deduplicates_and_ignores_non_python() -> None:
    evidence = "[path=a/src/pkg/fields.py b/src/pkg/fields.py]\n修复文件: src/pkg/fields.py\n"
    assert evidence_paths(evidence) == ["src/pkg/fields.py"]


def test_evidence_body_drops_padding_dots() -> None:
    assert evidence_body("\n" + " ." * 200) == ""


def test_runs_compresses_contiguous_line_numbers() -> None:
    assert runs({3, 4, 5, 9, 11, 12}) == [[3, 5], [9, 9], [11, 12]]


def test_parse_edits_reports_unparseable_answer() -> None:
    assert parse_edits("{broken") == (False, [])
    assert parse_edits('{"edits": "none"}') == (False, [])


def test_parse_edits_keeps_only_objects() -> None:
    ok, edits = parse_edits('{"edits": [{"file": "a.py", "first": 1, "last": 2}, 7]}')
    assert ok is True
    assert edits == [{"file": "a.py", "first": 1, "last": 2}]


def _edit(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "file": "src/pkg/fields.py",
        "replacement_lines_in_evidence": 0,
        "hunk_overlap": False,
        "file_in_evidence_paths": False,
    }
    base.update(overrides)
    return base


def test_classify_prefers_content_hit_over_hunk_hit() -> None:
    edits = [_edit(replacement_lines_in_evidence=2, hunk_overlap=True)]
    assert classify("body", ["src/pkg/fields.py"], [{"path": "x"}], True, edits) == "used_content"


def test_classify_reports_blank_evidence_first() -> None:
    assert classify("", ["a.py"], [], True, [_edit()]) == "no_evidence"


def test_classify_reports_unparseable_answer() -> None:
    assert classify("body", ["a.py"], [], False, []) == "undecidable_unparseable"


def test_classify_reports_empty_edits() -> None:
    assert classify("body", ["a.py"], [], True, []) == "no_edits"


def test_classify_reports_evidence_without_patch() -> None:
    assert classify("body", [], [], True, [_edit()]) == "evidence_without_patch"


def test_classify_reports_hunk_then_file_then_unused() -> None:
    hunks = [{"path": "a.py"}]
    assert classify("body", ["a.py"], hunks, True, [_edit(hunk_overlap=True)]) == "used_hunk"
    assert (
        classify("body", ["a.py"], hunks, True, [_edit(file_in_evidence_paths=True)])
        == "used_file_only"
    )
    assert classify("body", ["a.py"], hunks, True, [_edit()]) == "evidence_present_but_unused"


@pytest.mark.parametrize("limit", [0, 1])
def test_hunk_span_handles_zero_and_single_line_counts(limit: int) -> None:
    hunk = {"path": "a.py", "old_start": 4, "old_count": limit}
    assert hunk_span(hunk) == set(range(4, 4 + limit))
