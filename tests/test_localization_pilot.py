"""位置补读供给侧实测的测试（goal 提示词 P0-E）.

验收: 参考位置由程序从真修复推出且取最内层作用域、模块级改动不猜位置;
「位置给对」与「窗口够得着修复行」是两件事, 都如实报告; 汇总口径与拒绝覆盖。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import localization_pilot as lp
from benchmarks.coding.localization_metrics import CharTokenizer
from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.pilot_memory import publish

QUERY = "load should split tenant keys"
HEAD = "[request=abc session=abc message=m1 chars=0:9 role=assistant]\n"
FIX = HEAD + (
    "+++ b/demo/core.py\n@@ -2,3 +2,3 @@ def load(key):\n"
    "-    tenant = split(key)\n-    return tenant\n+    x\n"
)


def _part(expressible: bool) -> dict[str, Any]:
    """一道题在一个臂下的汇总字段（只含 summarize 读的键）。"""
    return {
        "expressible": expressible,
        "expressible_hunks": int(expressible),
        "editable_hunks": 1,
        "reads": int(expressible),
        "first_hit_read": 0 if expressible else None,
        "tokens": 7,
    }


def _row(expressible: bool) -> dict[str, Any]:
    """一道题的报告行, 各臂取同一份字段。"""
    return {"arms": dict.fromkeys(lp.REPORTED, _part(expressible))}


def _package(base: Path) -> None:
    """合成小包: load 的函数体远超摘录上限, 基线面不会展示它。"""
    package = base / "demo"
    package.mkdir(parents=True)
    (package / "core.py").write_text(
        "def load(key):\n    tenant = split(key)\n    return tenant\n" + "    x = 1\n" * 900,
        encoding="utf8",
    )
    (package / "util.py").write_text("def helper():\n    return 1\n", encoding="utf8")


def _harness(monkeypatch: pytest.MonkeyPatch, hunks: list[Any]) -> dict[str, Any]:
    """把检出与真修复抽取换成合成夹具, 返回一道题的报告行。"""
    monkeypatch.setattr(lp, "checkout", lambda repo, revision, root: _package(root))
    monkeypatch.setattr(lp, "gold_hunks", lambda repo, case: hunks)
    item = {"case": {"repo": "demo", "task": "t" * 40, "revision": "r" * 40, "query": QUERY}}
    return lp.task_row(item, Path("."), FIX, CharTokenizer())


def test_scope_owners_lists_qualified_names_and_skips_unparsable() -> None:
    """正常 / 边界: 限定名含嵌套; 解析不了的源码返回空。"""
    code = "class A:\n    def f(self):\n        return 1\n    def g(self):\n        return 2\n"
    assert lp.scope_owners(code) == [(1, 5, "A"), (2, 3, "A.f"), (4, 5, "A.g")]
    assert lp.scope_owners("def broken(:\n") == []


def test_gold_targets_takes_innermost_scope_and_reports_module_level() -> None:
    """正常 / 边界: 取最内层作用域并去重; 模块级改动与包外文件不猜位置。"""
    files = {
        "demo/a.py": "class A:\n    def f(self):\n        return 1\n\n\ndef top():\n    return 2\n"
    }
    hunks = [("demo/a.py", 3, 1), ("demo/a.py", 2, 1), ("demo/a.py", 5, 0), ("demo/b.py", 1, 1)]
    targets, missing = lp.gold_targets(files, hunks)
    assert targets == [("demo/a.py", "A.f")]
    assert missing == ["demo/a.py:5+0"]


def test_first_hit_counts_intersecting_reads_only() -> None:
    """正常 / 边界: 与参考修复相交的第一段才算命中; 插入 hunk 的前后一行都算锚点。"""

    class Read:
        def __init__(self, path: str, first: int, size: int) -> None:
            self.path, self.first, self.lines = path, first, ["x"] * size

    hunks = [("demo/a.py", 10, 2), ("demo/a.py", 40, 0)]
    assert lp.first_hit([Read("demo/a.py", 1, 5), Read("demo/a.py", 9, 4)], hunks) == 1
    assert lp.first_hit([Read("demo/a.py", 41, 3)], hunks) == 0
    assert lp.first_hit([Read("demo/a.py", 1, 5), Read("demo/b.py", 10, 2)], hunks) is None
    assert lp.first_hit([], hunks) is None


def test_task_row_reports_gain_and_locator_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常 / 边界: 位置给对且够得着 → 变为可表达; 位置给对但窗口够不着 → 如实仍不可表达。"""
    near = _harness(monkeypatch, [("demo/core.py", 3, 1), ("tests/test_core.py", 4, 1)])
    assert near["gold_targets"] == ["demo/core.py::load"]
    assert near["gold_targets_missing"] == []
    baseline = near["arms"][lp.BASELINE]
    assert baseline["expressible"] is False
    assert baseline["unexpressible"] == ["demo/core.py:3+1"]
    assert baseline["editable_hunks"] == 1  # 测试文件不算编辑目标
    gold = near["arms"][lp.GOLD_POSITION]
    assert gold["expressible"] is True
    assert gold["first_hit_read"] == 0
    assert gold["audit"] == {"demo/core.py::load": "delivered", "status": "labeled"}
    assert near["arms"]["history_pointer"]["expressible"] is True
    old = near["arms"]["old_fix_text"]
    assert old["reads"] == 0
    assert old["expressible"] is False
    assert old["text_chars"] > 0
    assert all(part["tokens"] <= 256 for part in near["arms"].values())

    far = _harness(monkeypatch, [("demo/core.py", 500, 1)])
    deep = far["arms"][lp.GOLD_POSITION]
    assert far["gold_targets"] == ["demo/core.py::load"]  # 位置是对的
    assert deep["reads"] == 1
    assert deep["expressible"] is False  # 窗口够不着
    assert deep["first_hit_read"] is None
    assert deep["unexpressible"] == ["demo/core.py:500+1"]


def test_summarize_counts_per_arm_and_handles_no_rows() -> None:
    """正常 / 边界: 逐臂汇总; 没有题时全部为 0。"""
    summary = lp.summarize([_row(True), _row(False)])
    gold = summary[lp.GOLD_POSITION]
    assert gold["expressible_tasks"] == 1
    assert gold["expressible_hunks"] == 1
    assert gold["tasks_with_reads"] == 1
    assert gold["tasks_first_hit"] == 1
    assert gold["tokens"] == 14
    assert set(summary) == set(lp.REPORTED)
    assert all(value == 0 for value in lp.summarize([])[lp.BASELINE].values())


def _turn(request: str) -> dict[str, Any]:
    """一条带回执的历史回合。"""
    return {
        "request_id": request,
        "session_id": request,
        "messages": [
            {"role": "user", "content": f"fix {request}"},
            {"role": "tool", "content": "tests/test_core.py::test_load FAILED\n"},
            {"role": "assistant", "content": FIX.split("\n", 1)[1]},
            {"role": "tool", "content": "tests/test_core.py::test_load PASSED\n"},
        ],
    }


def _case(task: str) -> dict[str, Any]:
    """一条题面。"""
    return {
        "repo": "demo",
        "task": task,
        "revision": "rev",
        "query": "split tenant",
        "kind": "bug",
        "nodes": [],
    }


def test_run_uses_rules_evidence_and_needs_the_prepared_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常 / 异常: 证据与预试验 rules 臂同源; 记忆库不在就拒绝, 不临时重建。"""
    exp, lab = tmp_path / "exp", tmp_path / "lab"
    exp.mkdir()
    (lab / "sources" / "demo" / ".git").mkdir(parents=True)
    items = [
        {"case": _case("t1"), "history": [_turn("r1")]},
        {"case": _case("t2"), "history": []},
    ]
    receipts = tmp_path / "receipts.json"
    receipts.write_text(json.dumps({"items": []}), encoding="utf8")
    with pytest.raises(PilotError, match="memory db for tag t not found"):
        lp.run(exp, receipts, [lab], tag="t", tokenizer=CharTokenizer())

    receipts.write_text(json.dumps({"items": items}), encoding="utf8")
    report, memory = publish(items, exp / "memory-t.sqlite")
    memory.close()
    seen: list[tuple[Any, ...]] = []

    def fake(item: dict[str, Any], repo: Path, evidence: str, tokenizer: Any) -> dict[str, Any]:
        seen.append((item["case"]["task"], repo, evidence))
        return {"repo": "demo", "task": item["case"]["task"], **_row(True)}

    monkeypatch.setattr(lp, "task_row", fake)
    payload = lp.run(exp, receipts, [lab], tag="t", tokenizer=CharTokenizer())
    assert payload["official_score"] is None
    assert payload["n_tasks"] == 2
    assert [row[0] for row in seen] == ["t1", "t2"]
    assert seen[0][1] == lab / "sources" / "demo"
    assert seen[0][2].startswith("[request=")
    assert "demo/core.py" in seen[0][2]
    assert seen[1][2] == ""  # 没有经验的题证据为空, 不编造
    assert payload["by_arm"][lp.GOLD_POSITION]["expressible_tasks"] == 2
    assert report["construction_ok"]


def test_main_writes_the_report_from_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """正常路径: 入口取分词器、调 run 并落盘; 报告原样写出（official_score 恒为 null）。"""
    calls: dict[str, Any] = {}
    monkeypatch.setattr(lp, "codec", lambda: "tokenizer")
    monkeypatch.setattr(
        lp,
        "run",
        lambda exp, receipts, labs, *, tag, tokenizer: (
            calls.update(tag=tag, tokenizer=tokenizer, labs=labs)
            or {"official_score": None, "by_arm": {}, "n_tasks": 0}
        ),
    )
    output = tmp_path / "out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "localization_pilot",
            "--exp",
            str(tmp_path / "exp"),
            "--receipts",
            str(tmp_path / "r.json"),
            "--lab",
            str(tmp_path),
            "--tag",
            "t",
            "--output",
            str(output),
        ],
    )
    lp.main()
    assert calls == {"tag": "t", "tokenizer": "tokenizer", "labs": [tmp_path]}
    assert json.loads(output.read_text("utf8"))["official_score"] is None


def test_main_refuses_to_overwrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """异常路径: 结果文件已存在时拒绝覆盖。"""
    output = tmp_path / "out.json"
    output.write_text("{}", encoding="utf8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "localization_pilot",
            "--exp",
            str(tmp_path),
            "--receipts",
            str(tmp_path / "r.json"),
            "--lab",
            str(tmp_path),
            "--output",
            str(output),
        ],
    )
    with pytest.raises(PilotError, match="refuse to overwrite"):
        lp.main()
