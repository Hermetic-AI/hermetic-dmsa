"""机制预试验供给侧与记忆侧的测试（goal 提示词 P1-A）.

验收: 四组交付的口径（无记忆为空、原文拼接、规则版共用 plan_delivery、核验结论置顶）;
检查节点与补丁位置线索的解析; 核验判定三分类; 记忆库写入后的表行数与可触发数。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from benchmarks.coding import pilot_supply as ps
from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.pilot_memory import publish, scope, table_counts, user_id


class CharTok:
    """一字符一 token 的假分词器。"""

    def encode(self, text: str) -> Any:
        return SimpleNamespace(ids=list(range(len(text))))

    def decode(self, ids: Any) -> str:
        return ""


CARD = (
    "[request=r1 session=r1 message=m1 chars=0:9 role=episode outcome=reported_success]\n"
    "[episode] 症状: fix cache\n验证: tests/test_cache.py::test_tenant PASSED\n"
    "```diff path=pkg/cache.py\n@@ -10,3 +10,3 @@ class Cache:\n-a\n+b\n"
)
PLAIN = (
    "[request=r2 session=r2 message=m2 chars=0:9 role=assistant]\n"
    "+++ b/pkg/util.py\n@@ -1,3 +1,3 @@ def split(key):\n-a\n+b\n"
)
FAILS = "tests/test_cache.py::test_tenant FAILED\n"


def hit(hit_id: str, content: str) -> SimpleNamespace:
    """一条检索命中。"""
    return SimpleNamespace(id=hit_id, content=content, score=1.0)


@pytest.fixture(autouse=True)
def _char_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """把 token 窗口换成按字符截断, 测试不依赖真实分词器。"""
    import benchmarks.coding.budget_inputs as inputs

    monkeypatch.setattr(inputs, "window_at", lambda tok, text, budget: text[:budget])


def test_card_checks_parses_labelled_lines_and_dedupes() -> None:
    """正常路径: 验证行带「验证:」前缀也能解析, 重复节点只留一个, 失败行不算。"""
    assert ps.card_checks(CARD + FAILS + "验证: tests/test_cache.py::test_tenant PASSED\n") == (
        "tests/test_cache.py::test_tenant",
    )
    assert ps.card_checks("no checks here") == ()


def test_patch_target_from_card_raw_diff_and_rejects_unnamed_context() -> None:
    """正常 / 边界: 卡片与原始差异都能给出 (路径, 符号); 非函数上下文或无差异返回 None。"""
    assert ps.patch_target(CARD) == ("pkg/cache.py", "Cache")
    assert ps.patch_target(PLAIN) == ("pkg/util.py", "split")
    assert ps.patch_target(PLAIN.replace("def split(key):", "if x:")) is None
    assert ps.patch_target("[request=r]\njust text\n") is None


def test_dedupe_exact_and_checkables_follow_units() -> None:
    """正常路径: 逐字重复只留第一条; 每个被验证的检查节点一条待查检查。"""
    hits = [hit("h1", CARD), hit("h2", CARD), hit("h3", PLAIN)]
    assert [h.id for h in ps.dedupe_exact(hits)] == ["h1", "h3"]
    units = ps.units_of(hits[:1], None)
    pending = ps.checkables(units)
    assert [(p.unit_id, p.check, p.cost) for p in pending] == [
        ("h1", "tests/test_cache.py::test_tenant", 32)
    ]
    assert ps.checkables(ps.units_of([hit("h3", PLAIN)], None)) == []


def test_verify_classifies_real_exit_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常 / 边界: 失败 = 复现, 通过 = 已修好, 其余 = 不可用; 同一检查只跑一次。"""
    calls: list[str] = []
    codes = {"a": 1, "b": 0, "c": 5}

    def fake(repo: object, revision: str, root: object, nodes: list[str]) -> tuple[int, str]:
        calls.extend(nodes)
        return codes[nodes[0]], ""

    monkeypatch.setattr(ps, "independent_tests", fake)
    selected = [ps.Checkable(unit_id="u", check=name, cost=1) for name in ("a", "a", "b", "c")]
    outcomes = ps.verify(selected, Path("."), {"revision": "rev"}, Path("."))
    assert sorted(outcomes.values()) == ["already_fixed", "reproduces", "unavailable"]
    assert calls == ["a", "b", "c"]


def test_build_supply_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常路径: 无记忆为空; 原文拼接; 规则版与 never 核验臂共用 plan_delivery。"""
    hits = [hit("h1", CARD), hit("h2", PLAIN)]
    nomem = ps.build_supply("nomem", hits, tokenizer=CharTok(), budget=999)
    assert nomem.text == ""
    assert nomem.n_hits == 0
    raw = ps.build_supply("raw", hits, tokenizer=CharTok(), budget=999)
    assert raw.text.startswith("[request=r1")
    assert raw.n_hits == 2
    rules = ps.build_supply("rules", hits, tokenizer=CharTok(), budget=999)
    never = ps.build_supply("verify_never", hits, tokenizer=CharTok(), budget=999)
    assert rules.text == never.text
    assert rules.ledger["per_stage"]["delivered"] == 2


def test_verify_arm_puts_notes_first_and_needs_outcomes() -> None:
    """正常 / 异常: 核验结论行在正文最前; 缺核验结果或臂名未知都拒绝。"""
    hits = [hit("h1", CARD)]
    with pytest.raises(PilotError, match="needs outcomes"):
        ps.build_supply("verify_active", hits, tokenizer=CharTok(), budget=999)
    with pytest.raises(PilotError, match="unknown pilot arm"):
        ps.build_supply("vibes", hits, tokenizer=CharTok(), budget=999)
    supply = ps.build_supply(
        "verify_active",
        hits,
        tokenizer=CharTok(),
        budget=999,
        outcomes={("h1", "tests/test_cache.py::test_tenant"): "already_fixed"},
        cutoff="abcdef1234",
    )
    assert supply.text.startswith(
        "[verify already_fixed] tests/test_cache.py::test_tenant on current abcdef1\n"
    )
    assert supply.meta["verification"] == {"reproduces": 0, "already_fixed": 1, "unavailable": 0}
    assert supply.ledger["per_stage"]["check_executed"] == 1


def turn(request: str, with_receipt: bool) -> dict:
    """一条历史回合: 带或不带真实回执。"""
    messages: list[dict[str, str]] = [{"role": "user", "content": f"fix {request}"}]
    if with_receipt:
        messages.append({"role": "tool", "content": FAILS})
    messages.append({"role": "assistant", "content": PLAIN.split("\n", 1)[1]})
    if with_receipt:
        messages.append({"role": "tool", "content": "tests/test_util.py::test_split PASSED\n"})
        messages[1]["content"] = "tests/test_util.py::test_split FAILED\n"
    return {"request_id": request, "session_id": request, "messages": messages}


def case(repo: str, task: str) -> dict:
    """一条题面。"""
    return {
        "repo": repo,
        "task": task,
        "revision": "rev",
        "query": "split keys",
        "kind": "bug",
        "nodes": [],
    }


def test_publish_counts_cards_and_switch_eligibility(tmp_path: Path) -> None:
    """正常路径: 带回执的回合生成经验卡与证据字段, 可触发数随之大于 0。"""
    items = [
        {"case": case("demo", "t1"), "history": [turn("r1", True)]},
        {"case": case("demo", "t2"), "history": [turn("r2", False)]},
    ]
    report, memory = publish(items, tmp_path / "m.db")
    try:
        first, second = (table_counts(memory, scope(index, "demo")) for index in (0, 1))
        assert first["episode_cards"] == 1
        assert first["evidence_fields_validation"] == 1
        assert second["episode_cards"] == 0  # 没有回执的回合不产生卡
        assert report["construction_ok"]
        assert report["n_tasks_with_card"] == 1
        assert (
            report["switch_eligibility"]["switches"]["verification_weight"]["contrast"][
                "n_eligible"
            ]
            == 1
        )
        assert user_id(3) == "pilot-3"
    finally:
        memory.close()


def test_publish_refuses_to_reuse_an_existing_db(tmp_path: Path) -> None:
    """异常路径: 已存在的记忆库不覆盖。"""
    db = tmp_path / "m.db"
    db.write_text("", encoding="utf8")
    with pytest.raises(PilotError, match="refuse to reuse"):
        publish([{"case": case("demo", "t1"), "history": []}], db)
