"""复杂条件评测的标注、评分和不重复计分检查。"""

from benchmarks.scope_complex_cases import CASES
from benchmarks.scope_complex_score import binding_count, match_count, relation_links, score
from benchmarks.scope_long_cases import CASES as LONG_CASES


def test_gold_spans_and_groups() -> None:
    assert len(CASES) == 24
    assert sum(1 for group, _, _ in CASES if group == "negative") == 4
    for _, text, targets in CASES:
        for fact, cond, role in targets:
            assert fact in text
            assert cond in text
            assert role in {"限制", "排除", "未决"}


def test_long_gold_spans() -> None:
    assert len(LONG_CASES) == 4
    for _, text, targets in LONG_CASES:
        assert len(text) >= 75
        for fact, condition, _ in targets:
            assert fact in text
            assert condition in text


def test_one_large_output_cannot_cover_two_targets() -> None:
    assert match_count(["华南", "六月"], ["华南六月"], False) == 1
    assert match_count(["华南", "六月"], ["华南六月"], True) == 0
    assert match_count(["华南", "六月"], ["华南", "六月"], True) == 2


def test_binding_requires_matching_role_and_target() -> None:
    links = [{"fact": {"text": "80元"}, "condition": {"text": "六月"}, "role": "限制"}]
    assert binding_count([["80元", "六月", "限制"]], links) == 1
    assert binding_count([["60元", "六月", "限制"]], links) == 0
    assert binding_count([["80元", "六月", "排除"]], links) == 0


def test_relation_normalization() -> None:
    gliner = {
        "relations": {
            "relation_extraction": {
                "排除条件": [{"head": {"text": "发货"}, "tail": {"text": "暴雨"}}]
            }
        }
    }
    pp = {
        "relations": [{"事实": [{"text": "发货", "relations": {"排除条件": [{"text": "暴雨"}]}}]}]
    }
    for output in (gliner, pp):
        assert binding_count([["发货", "暴雨", "排除"]], relation_links(output)) == 1
    empty = {
        "relations": [
            {"事实": [{"text": "无相应实体", "relations": {"适用条件": [{"text": "暴雨"}]}}]}
        ]
    }
    assert relation_links(empty) == []


def test_negative_and_failure_counted() -> None:
    report = {
        "model": "gliner",
        "rows": [
            {
                "group": "negative",
                "text": "会议结束",
                "gold": [],
                "error": None,
                "seconds": 1,
                "result": {"raw": {"entities": {"适用条件": ["会议"]}}},
            },
            {
                "group": "negative",
                "text": "完成",
                "gold": [],
                "error": "failed",
                "seconds": 1,
                "result": {},
            },
        ],
    }
    group = score(report)["groups"]["negative"]
    assert group["negative_with_output"] == 1
    assert group["errors"] == 1
    assert group["cases"] == 2


def test_no_entity_marker_is_not_an_extraction() -> None:
    report = {
        "model": "pp05",
        "rows": [
            {
                "group": "negative",
                "text": "完成",
                "gold": [],
                "error": None,
                "seconds": 1,
                "result": {"raw": [{"适用条件": [{"text": "无相应实体"}]}]},
            }
        ],
    }
    assert score(report)["groups"]["negative"]["negative_with_output"] == 0


def test_invalid_fact_not_counted_as_binding() -> None:
    report = {
        "model": "pp05",
        "rows": [
            {
                "group": "cross",
                "text": "六月金额80元",
                "gold": [["80元", "六月", "限制"]],
                "error": None,
                "seconds": 1,
                "result": {
                    "raw": [],
                    "relations": [
                        {
                            "事实": [
                                {"text": "80元,60元", "relations": {"适用条件": [{"text": "六月"}]}}
                            ]
                        }
                    ],
                },
            }
        ],
    }
    group = score(report)["groups"]["cross"]
    assert group["links_invalid_source"] == 1
    assert group["binding"] == 0


def test_qwen_no_alert_does_not_imply_correct() -> None:
    report = {
        "model": "qwen8",
        "rows": [
            {
                "group": "code",
                "text": "3.12未测试",
                "gold": [["未测试", "3.12", "未决"]],
                "error": None,
                "seconds": 1,
                "result": {
                    "scanned": [{"text": "3.12"}],
                    "issues": [],
                    "links": [
                        {"fact": {"text": "未测试"}, "condition": {"text": "3.12"}, "role": "限制"}
                    ],
                },
            }
        ],
    }
    group = score(report)["groups"]["code"]
    assert group["quiet_cases"] == 1
    assert group["quiet_incomplete"] == 1
    assert group["binding"] == 0
