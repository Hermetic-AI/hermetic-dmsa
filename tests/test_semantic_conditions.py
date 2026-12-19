"""条件扫描、绑定、逐字证据和开发评分回归，不依赖模型服务。"""

import json
from typing import Any

import pytest

from benchmarks.semantic_conditions import CASES, score
from dmsa.memory.adapters.semantic_conditions import SCAN, Candidate, extract
from dmsa.memory.coding.models import CodingMemoryValidationError

TEXT = "华东住宿改为650元，交通80元。仅住宿限四月。"


def sample(
    conditions: list[str], bindings: list[tuple[str, str, str]], text: str = TEXT
) -> Candidate:
    def complete(task: str, doc: str) -> str:
        assert doc == text
        if task == SCAN:
            return json.dumps({"items": conditions})
        return json.dumps(
            {
                "facts": ["650元", "80元"],
                "links": [{"fact": f, "condition": c, "role": r} for f, c, r in bindings],
            }
        )

    return extract(text, complete)


def test_evidence() -> None:
    pred = sample(["华东", "四月"], [("650元", "四月", "限制"), ("650元", "华东", "限制")])
    assert not pred.issues
    assert len(pred.links) == 2
    for link in pred.links:
        assert link.fact.text == "650元"
        assert TEXT[link.condition.start : link.condition.end] == link.condition.text


@pytest.mark.parametrize("condition", ["五月", "", "四月"])
def test_unverified_spans(condition: str) -> None:
    pred = sample([condition], [("650元", condition, "限制")], TEXT + "四月")
    assert not pred.links
    assert pred.issues


def test_unbound_and_disagreement() -> None:
    assert sample(["四月"], []).issues
    assert sample([], [("650元", "四月", "限制")]).issues
    assert sample(["四月"], [("不存在", "四月", "限制")]).issues
    assert sample([], []).issues


def test_conflict() -> None:
    assert sample(["四月"], [("650元", "四月", "未决")]).issues
    pred = sample(["四月"], [("650元", "四月", "限制"), ("650元", "四月", "排除")])
    assert any("冲突" in msg for msg in pred.issues)


def test_overlap() -> None:
    pred = sample(["650元"], [("650元", "650元", "限制")])
    assert not pred.links
    assert any("重叠" in msg for msg in pred.issues)


def test_review_multiple_targets_and_exclusions() -> None:
    pred = sample(["四月"], [("650元", "四月", "限制"), ("80元", "四月", "限制")])
    assert len(pred.links) == 2
    assert any("多个目标" in msg for msg in pred.issues)
    pred = sample(["四月"], [("650元", "四月", "排除")])
    assert any("未验证" in msg for msg in pred.issues)


@pytest.mark.parametrize(
    ("text", "reply"),
    [("", "{}"), ("a" * 1201, "{}"), ("a", "xxx"), ("a", "[]"), ("a", '{"items":{}}')],
)
def test_invalid(text: str, reply: str) -> None:
    with pytest.raises(CodingMemoryValidationError):
        extract(text, lambda task, doc: reply)


def test_targets() -> None:
    rows: list[dict[str, Any]] = []
    for _, doc, fact, terms, role in CASES:
        scan = [{"text": t} for t in terms.split("|")]
        links = [{"fact": {"text": fact}, "condition": c, "role": role} for c in scan]
        rows.append({"text": doc, "seconds": 1, "issues": [], "scanned": scan, "links": links})
    rows[2]["links"][0]["fact"]["text"] = "80元"
    rows[-1]["scanned"] = []
    stats = score(rows)
    assert stats["中文"]["binding_missed"] == 1
    assert stats["中文"]["binding_exact"] == 6
    assert stats["中文"]["scan_missed"] == 0
    assert stats["新领域"]["scan_missed"] == 1
    assert stats["别名"]["seconds_per_1000"] == 1000
