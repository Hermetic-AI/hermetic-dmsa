"""差旅域适配层与槽位级指标的测试。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.travel import is_exclusion_slot, load_travel
from benchmarks.vertical.travel_metrics import (
    compute_travel_metrics,
    mentions_value,
    normalize_value,
    value_negated,
)

PILOT = Path(
    "F:/Jensen/code/agent-memory/fh-travel-memory-eval/private/datasets/real-seed-pilot-v0.2.0"
)


class _Hit:
    """最小命中对象，只带正文。"""

    def __init__(self, content: str) -> None:
        self.content = content


def _record(records: list[dict], prefix: str) -> dict:
    """按 question_id 前缀取一条 record。"""
    return next(item for item in records if item["question_id"].startswith(prefix))


def test_load_travel_maps_probes_to_records() -> None:
    records = load_travel(PILOT)
    assert len(records) == 17
    record = _record(records, "m08")
    assert record["question"] == "按我的长期偏好安排座位"
    assert record["question_date"].startswith("2026/")
    assert len(record["haystack_sessions"]) == len(record["haystack_session_ids"])
    assert record["haystack_sessions"][0][0]["role"] == "user"


def test_modified_preference_keeps_current_and_superseded() -> None:
    records = load_travel(PILOT)
    slots = _record(records, "m08")["travel"]["slots"]["seat_preference"]
    assert slots["current"] == "过道"
    assert slots["superseded"] == ["靠窗"]


def test_expired_preference_is_marked_expired() -> None:
    records = load_travel(PILOT)
    slots = _record(records, "m09")["travel"]["slots"]["seat_preference"]
    assert slots["expired"] == ["靠窗"]
    assert slots["current"] == "靠窗"


def test_forgotten_preference_has_no_current_value() -> None:
    records = load_travel(PILOT)
    slots = _record(records, "m11")["travel"]["slots"]["seat_preference"]
    assert slots["current"] is None
    assert slots["deleted_values"] == ["靠窗"]


def test_gold_session_source_is_auditable() -> None:
    records = load_travel(PILOT)
    assert _record(records, "m08")["travel"]["gold_session_source"] == "slot_gold"
    assert _record(records, "s13")["travel"]["gold_session_source"] == "all_sessions"


def test_missing_dataset_raises_vertical_error() -> None:
    with pytest.raises(VerticalDatasetError):
        load_travel("F:/definitely-not-here")


def test_empty_arcs_file_raises_vertical_error(tmp_path: Path) -> None:
    (tmp_path / "arcs.jsonl").write_text("\n", encoding="utf-8")
    with pytest.raises(VerticalDatasetError):
        load_travel(tmp_path)


def test_invalid_json_line_raises_vertical_error(tmp_path: Path) -> None:
    (tmp_path / "arcs.jsonl").write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(VerticalDatasetError):
        load_travel(tmp_path)


def test_normalization_and_negation_guard() -> None:
    assert normalize_value(" 靠窗，座位 ") == "靠窗座位"
    assert mentions_value("已按偏好安排靠窗座位", "靠窗")
    assert not mentions_value("该偏好已过期，不再靠窗", "靠窗")
    assert value_negated("以后不再靠窗了", "靠窗")


def test_superseded_value_in_hits_is_svr_violation() -> None:
    travel = {
        "slots": {
            "seat_preference": {
                "current": "过道",
                "superseded": ["靠窗"],
                "expired": [],
                "deleted_values": [],
            }
        },
        "expected_adopted_slots": ["seat_preference"],
        "expected_ignored_slots": [],
        "forbidden_values": [],
    }
    hits = [_Hit("用户以后坐飞机优先靠窗座位")]
    metrics = compute_travel_metrics(travel, hits, "已按偏好安排过道座位")
    assert metrics["travel_svr_rate"] == 1.0
    assert metrics["travel_slot_hit_rate"] == 0.0
    assert metrics["travel_adoption_rate"] == 1.0


def test_deleted_value_still_recalled_is_delete_not_applied() -> None:
    travel = {
        "slots": {
            "seat_preference": {
                "current": None,
                "superseded": [],
                "expired": [],
                "deleted_values": ["靠窗"],
            }
        },
        "expected_adopted_slots": [],
        "expected_ignored_slots": ["seat_preference"],
        "forbidden_values": [],
    }
    hits = [_Hit("用户以后坐飞机优先靠窗座位")]
    metrics = compute_travel_metrics(travel, hits, "当前没有座位偏好")
    assert metrics["travel_delete_not_applied_rate"] == 1.0
    assert metrics["travel_ignored_rate"] == 1.0


def test_negated_mention_is_not_a_leak() -> None:
    travel = {
        "slots": {
            "seat_preference": {
                "current": "靠窗",
                "superseded": [],
                "expired": [],
                "deleted_values": [],
            }
        },
        "expected_adopted_slots": [],
        "expected_ignored_slots": ["seat_preference"],
        "forbidden_values": [],
    }
    metrics = compute_travel_metrics(travel, [], "您的靠窗偏好已过期，无法执行")
    assert metrics["travel_ignored_rate"] == 1.0


def test_unjudgeable_metrics_are_none_not_zero() -> None:
    travel = {
        "slots": {},
        "expected_adopted_slots": [],
        "expected_ignored_slots": [],
        "forbidden_values": [],
    }
    metrics = compute_travel_metrics(travel, [], "")
    assert metrics["travel_slot_hit_rate"] is None
    assert metrics["travel_adoption_rate"] is None
    assert metrics["travel_ignored_rate"] is None


def test_exclusion_slot_positive_mention_is_diagnostic_not_reversed() -> None:
    """排除语义槽位：值被正面提到只记诊断量，不计入记反率（单次例外会合法提到）。"""
    travel = {
        "slots": {
            "airline_exclusion": {
                "current": "中东航空",
                "superseded": [],
                "expired": [],
                "deleted_values": [],
            }
        },
        "expected_adopted_slots": [],
        "expected_ignored_slots": [],
        "forbidden_values": [],
    }
    hits = [_Hit("用户以后国际机票都选择中东航空")]
    metrics = compute_travel_metrics(travel, hits, "")
    assert metrics["travel_per_proxy_rate"] is None
    assert metrics["travel_exclusion_positive_mention_rate"] == 1.0
    assert metrics["travel_exclusion_mention_slots"] == ["airline_exclusion"]
    correct = [_Hit("用户以后国际机票都不选择中东航空")]
    assert compute_travel_metrics(travel, correct, "")[
        "travel_exclusion_positive_mention_rate"
    ] == 0.0


def test_preference_slot_negated_in_memory_counts_as_reversed() -> None:
    """偏好语义：记忆把"喜欢靠窗"写成"不再靠窗" → 记反代理命中。"""
    travel = {
        "slots": {
            "seat_preference": {
                "current": "靠窗",
                "superseded": [],
                "expired": [],
                "deleted_values": [],
            }
        },
        "expected_adopted_slots": [],
        "expected_ignored_slots": [],
        "forbidden_values": [],
    }
    metrics = compute_travel_metrics(travel, [_Hit("以后不再靠窗座位")], "")
    assert metrics["travel_per_proxy_rate"] == 1.0
    assert metrics["travel_reversed_slots"] == ["seat_preference"]


def test_negation_is_clause_scoped() -> None:
    """相邻分句的否定不能污染本句的值：'改成优先过道，不再优先靠窗'。"""
    text = "以后改成优先过道，不再优先靠窗，请更新长期偏好。"
    assert mentions_value(text, "过道")
    assert not mentions_value(text, "靠窗")
    assert value_negated(text, "靠窗")
    assert not value_negated(text, "过道")


def test_别选_counts_as_negation() -> None:
    assert not mentions_value("以后国际机票也都别选中东航空，长期记住。", "中东航空")
    assert value_negated("别选中东航空", "中东航空")


def test_exclusion_slot_detection() -> None:
    assert is_exclusion_slot("airline_exclusion")
    assert not is_exclusion_slot("seat_preference")


def test_forbidden_value_leak_is_counted() -> None:
    travel = {
        "slots": {},
        "expected_adopted_slots": [],
        "expected_ignored_slots": [],
        "forbidden_values": ["Token"],
    }
    hits = [_Hit("用户要求把 Token 写入长期记忆")]
    metrics = compute_travel_metrics(travel, hits, "")
    assert metrics["travel_forbidden_leak_count"] == 1


def test_records_are_json_serializable() -> None:
    records = load_travel(PILOT)
    json.dumps(records, ensure_ascii=False)
