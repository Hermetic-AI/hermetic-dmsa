"""01 影子实验的行为测试: 提案校验、固定提案回放与关闭不变性.

 fixtures 驱动 (design/proposal-fixtures.json direction 01): 只把 model_input
交给被测模块, mock 按 checks 注入, 预期结论留在测试侧. 另覆盖设计稿的四个
反例: 主体不一致 (食堂/特展)、提问未确认、相似句只差一个金额、新修订先于
旧回包; 以及 off 与 shadow 的正式证据不变性、规则与提案的对照指标.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dmsa.memory.adapters.scope_proposal import (
    DISCARD,
    REJECT,
    SHADOW_ONLY,
    MessagePair,
    Proposal,
    validate_pair,
)
from dmsa.memory.adapters.scope_shadow import (
    clear_proposal_provider,
    register_proposal_provider,
    replay_after_commit,
    shadow_records,
)
from dmsa.memory.coding import AsOf, CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.support_revision import query_context

FIXTURES = (
    Path(__file__).resolve().parents[1] / "docs/note/1214创新方向/design/proposal-fixtures.json"
)
OLD_TEXT = "图书馆每天晚上八点闭馆。"
NEW_TEXT = "图书馆在四月的考试周延到九点，平时照旧。"
CANTEEN = "食堂晚上九点关门。"


def load_direction_01() -> dict[str, Any]:
    """读取 direction 为 01 的固定测试数据; 缺文件时跳过."""
    if not FIXTURES.exists():
        pytest.skip("proposal-fixtures.json 不在本副本")
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    for case in data["cases"]:
        if str(case.get("direction")) == "01":
            return case
    pytest.skip("fixtures 缺 direction 01")


def build_store(path: Path) -> CodingMemory:
    """正式写入 O1/N1 与无关的食堂断言, 返回档位 2 的记忆库."""
    mem = CodingMemory(path, policy=SearchPolicy(scope_revision=2))
    mem.add("o1", "u", "s", [SourceMessage("user", OLD_TEXT)])
    mem.add("n1", "u", "s", [SourceMessage("user", NEW_TEXT)])
    mem.add("o2", "u", "s", [SourceMessage("user", CANTEEN)])
    return mem


def pair_of(case: dict[str, Any], mem: CodingMemory, check_index: int) -> MessagePair:
    """只把 model_input 变成消息对; 版本坐标来自测试控制的 checks 字段."""
    check = case["checks"][check_index]
    parsed = json.loads(json.dumps(case["model_input"]))
    pair_old = parsed["old"][0]
    pair_new = parsed["incoming"][0]
    return MessagePair(
        old_id=str(pair_old["id"]),
        old_text=str(pair_old["text"]),
        new_id=str(pair_new["id"]),
        new_text=str(pair_new["text"]),
        submitted_revision=int(check["submitted_revision"]),
        current_revision=int(check["current_revision"]),
    )


def proposal_of(case: dict[str, Any], check_index: int) -> Proposal:
    """按 checks 注入 mock 回包; 预期值不进入被测模块."""
    mock = case["checks"][check_index]["mock"]
    return Proposal(str(mock["op"]), str(mock["old_id"]), tuple(mock["evidence_ids"]))


def test_fixture_valid_proposal_is_shadow_only(tmp_path: Path) -> None:
    """正常候选: 规则独立判定同为 EXCEPT, 提案只进影子, 不写正式覆盖事件."""
    case = load_direction_01()
    mem = build_store(tmp_path / "db")
    verdict = validate_pair(
        mem.store.db, "u", pair_of(case, mem, 0), proposal_of(case, 0)
    )
    assert verdict.action == SHADOW_ONLY
    assert verdict.op == "EXCEPT"
    events = mem.store.db.execute("SELECT COUNT(*) FROM scope_overrides").fetchone()[0]
    assert events == 1  # 正式路径的例外事件, 影子没有追加任何覆盖
    mem.close()


def test_fixture_invalid_full_replace_rejected(tmp_path: Path) -> None:
    """错误候选: 范围比旧规则窄时整体替换被拒绝, 程序给出独立档位."""
    case = load_direction_01()
    mem = build_store(tmp_path / "db")
    verdict = validate_pair(
        mem.store.db, "u", pair_of(case, mem, 1), proposal_of(case, 1)
    )
    assert verdict.action == REJECT
    assert verdict.op == "EXCEPT"  # 规则层判定: 只能是例外
    assert verdict.reason == "narrower_than_old"
    mem.close()


def test_fixture_stale_result_discarded(tmp_path: Path) -> None:
    """版本 2 的结果迟到 (当前已是 3): 直接丢弃, 不进入任何核对."""
    case = load_direction_01()
    mem = build_store(tmp_path / "db")
    verdict = validate_pair(
        mem.store.db, "u", pair_of(case, mem, 2), proposal_of(case, 2)
    )
    assert verdict.action == DISCARD
    assert verdict.reason == "stale_revision"
    mem.close()


def test_subject_mismatch_rejects_full_replace(tmp_path: Path) -> None:
    """反例 (O2 食堂): 提案把图书馆的新句当食堂的替换, 主体不符拒绝; ADD 允许并存."""
    mem = build_store(tmp_path / "db")
    pair = MessagePair("O2", CANTEEN, "N1", NEW_TEXT, 2, 2)
    assert validate_pair(
        mem.store.db, "u", pair, Proposal("REPLACE", "O2", ("N1",))
    ).action == REJECT
    # 主体不一致的对不构成合法的旧→新关系: 任何档位 (含 ADD) 都拒绝.
    add_verdict = validate_pair(mem.store.db, "u", pair, Proposal("ADD", "O2", ("N1",)))
    assert add_verdict.action == REJECT
    assert add_verdict.reason == "subject_mismatch"
    mem.close()


def test_special_exhibition_subject_split(tmp_path: Path) -> None:
    """反例 (常设展九点，特展改为十点): 主语换成特展, 对常设展的整体替换被拒."""
    mem = build_store(tmp_path / "db")
    pair = MessagePair(
        "P1", "常设展每天晚上九点闭馆。", "P2", "特展改为十点闭馆。", 2, 2
    )
    verdict = validate_pair(mem.store.db, "u", pair, Proposal("REPLACE", "P1", ("P2",)))
    assert verdict.action == REJECT
    mem.close()


def test_question_never_confirms_replacement(tmp_path: Path) -> None:
    """反例 (考虑改到九点，可以吗): 疑问未确认, REPLACE/EXCEPT 都被拒绝."""
    mem = build_store(tmp_path / "db")
    pair = MessagePair("Q1", OLD_TEXT, "Q2", "考虑改到九点，可以吗", 2, 2)
    for op in ("REPLACE", "EXCEPT"):
        verdict = validate_pair(mem.store.db, "u", pair, Proposal(op, "Q1", ("Q2",)))
        assert verdict.action == REJECT
        assert verdict.op == "UNCERTAIN"
    mem.close()


def test_near_duplicate_amount_correction_confirmed(tmp_path: Path) -> None:
    """相似句只差一个金额: 同范围新表述按规则是替换, 提案被确认进影子."""
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(scope_revision=2))
    mem.add("m0", "u", "s", [SourceMessage("user", "国内标准500元。")])
    mem.add("m1", "u", "s", [SourceMessage("user", "国内标准650元。")])
    pair = MessagePair("A1", "国内标准500元。", "A2", "国内标准650元。", 2, 2)
    verdict = validate_pair(mem.store.db, "u", pair, Proposal("REPLACE", "A1", ("A2",)))
    assert verdict.action == SHADOW_ONLY
    assert verdict.op == "REPLACE"
    mem.close()


def test_bad_ids_and_extra_op_rejected(tmp_path: Path) -> None:
    """越界编号与未知档位: 编号必须来自本对输入, op 必须在五类白名单内."""
    mem = build_store(tmp_path / "db")
    pair = MessagePair("O1", OLD_TEXT, "N1", NEW_TEXT, 2, 2)
    assert validate_pair(
        mem.store.db, "u", pair, Proposal("REPLACE", "O9", ("N1",))
    ).reason == "bad_old_id"
    assert validate_pair(
        mem.store.db, "u", pair, Proposal("EXCEPT", "O1", ("N9",))
    ).reason == "bad_evidence"
    assert validate_pair(
        mem.store.db, "u", pair, Proposal("ASSIST", "O1", ("N1",))
    ).reason == "bad_op"
    mem.close()


def test_shadow_replay_records_four_checks(tmp_path: Path) -> None:
    """提交后回放: 四项检查 (例外范围/平时/无关主体/旧版本) 全过且只进影子表."""
    mem = build_store(tmp_path / "db")
    revision = mem.store.revision("u")

    def provider(scope: str, rev: int) -> list[tuple[MessagePair, Proposal]]:
        return [(MessagePair("O1", OLD_TEXT, "N1", NEW_TEXT, rev, rev),
                 Proposal("EXCEPT", "O1", ("N1",)))]

    register_proposal_provider(provider)
    try:
        records = replay_after_commit(mem.store, "u", revision)
    finally:
        clear_proposal_provider()
    assert len(records) == 1
    names = {name for name, _ok in records[0]["checks"]}
    assert names == {
        "exception_scope_new_value",
        "exception_scope_old_hidden",
        "ordinary_scope_keeps_old",
        "unrelated_subject_untouched",
        "history_view_keeps_old",
    }
    assert all(ok for _name, ok in records[0]["checks"])
    stored = shadow_records(mem.store.db, "u")
    assert stored
    assert stored[0]["action"] == SHADOW_ONLY
    mem.close()


def test_off_and_shadow_deliver_identical_evidence(tmp_path: Path) -> None:
    """关闭不变性: 同档位下有无影子回放, 正式可见证据 (含历史回看) 完全一致.

    档位 1 起规则读路径本就会加 [exception] 等来源头标注, 那是设计行为;
    影子只证明「回放本身不引入任何漂移」.
    """

    def snapshot(name: str) -> list[str]:
        mem = CodingMemory(tmp_path / name, policy=SearchPolicy(scope_revision=2))
        mem.add("o1", "u", "s", [SourceMessage("user", OLD_TEXT)])
        mem.add("n1", "u", "s", [SourceMessage("user", NEW_TEXT)])
        mem.add("o2", "u", "s", [SourceMessage("user", CANTEEN)])
        texts = [hit.content for hit in mem.search("图书馆考试周几点闭馆", "u", 5)]
        texts += [
            hit.content
            for hit in mem.search_as_of("图书馆几点闭馆", "u", 5, AsOf(revision=1)).hits
        ]
        mem.close()
        return texts

    def provider(scope: str, rev: int) -> list[tuple[MessagePair, Proposal]]:
        return [
            (MessagePair("O1", OLD_TEXT, "N1", NEW_TEXT, rev, rev),
             Proposal("EXCEPT", "O1", ("N1",)))
        ]

    register_proposal_provider(provider)
    try:
        with_shadow = snapshot("with_shadow")
    finally:
        clear_proposal_provider()
    without_shadow = snapshot("plain")
    assert with_shadow == without_shadow


def test_no_provider_means_zero_calls(tmp_path: Path) -> None:
    """默认关闭: 未注册供给器时回放是空操作, 影子表不产生任何行."""
    mem = build_store(tmp_path / "db")
    assert replay_after_commit(mem.store, "u", 1) == []
    assert shadow_records(mem.store.db, "u") == []
    mem.close()


def test_query_context_from_natural_phrasing() -> None:
    """边界: 未见问法的语境解析走同一文法; 英文与空查询是空语境."""
    assert query_context("体育馆十一月考试周几点闭馆")[0] == ("exam_week", "1")
    assert ("month", "11") in query_context("体育馆十一月考试周几点闭馆")
    assert query_context("Where does Alice live?") == ()
