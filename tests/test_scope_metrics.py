"""三方法对照与规则版指标: 误覆盖率 / 应改未改对率 / 相邻分支成对全对率 / 旧版本污染.

对应 01 提示词第一阶段的必须对照: 同一组标注开发样例上比较「旧实现」「按条件
分键取最新」「局部覆盖」三种更新策略, 两类指标 (误覆盖、应改未改对) 必须同时
看, 并报告相邻分支成对全对与旧版本污染. 结论边界如实标注: 样例是手填标签的
合成开发集, 只证明标注范围检查通过; 未标注自然语言的验收要经 05 接线后的
Search 与 06 复测, 本文件不能替代.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from dmsa.memory.adapters.fact_supersede import reconcile_on_insert
from dmsa.memory.adapters.text import FACT, TEMPORARY, fact_hits
from dmsa.memory.coding import CodingMemory, SourceMessage
from dmsa.memory.coding.schema import SCHEMA
from dmsa.memory.kernel.scope_guards import guard_matches_context
from dmsa.memory.kernel.scope_revision import visible_claims

SCOPE = "test"
YEAR = date.today().year
WORKDAY = (("day_class", "workday"),)
WEEKEND = (("day_class", "weekend"),)


@dataclass(frozen=True)
class Query:
    """一条带标注期望的检查: 现行结论必须恰为 expect."""

    scen: str
    kind: str  # keep=本应保留 / fix=必须改对 / history=旧版本回看
    expect: frozenset[str]
    context: tuple[tuple[str, str], ...] = ()
    day: str = ""
    rev: int | None = None
    subject: str = ""
    relation: str = "preference"


@dataclass(frozen=True)
class Scenario:
    """一组有序写入与标注查询."""

    name: str
    adds: tuple[str, ...]
    queries: tuple[Query, ...] = field(default_factory=tuple)


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("S1 并存A序", ("我喜欢在工作日喝咖啡。", "我喜欢在周末喝茶。"), (
        Query("S1", "keep", frozenset({"咖啡"}), WORKDAY),
        Query("S1", "keep", frozenset({"茶"}), WEEKEND),
    )),
    Scenario("S2 并存B序", ("我喜欢在周末喝茶。", "我喜欢在工作日喝咖啡。"), (
        Query("S2", "keep", frozenset({"咖啡"}), WORKDAY),
        Query("S2", "keep", frozenset({"茶"}), WEEKEND),
    )),
    Scenario("S3 工作日改牛奶", (
        "我喜欢在工作日喝咖啡。", "我喜欢在周末喝茶。", "工作日改喝牛奶，不再喝咖啡，周末不变。",
    ), (
        Query("S3", "fix", frozenset({"牛奶"}), WORKDAY),
        Query("S3", "keep", frozenset({"茶"}), WEEKEND),
        Query("S3", "history", frozenset({"咖啡"}), WORKDAY, rev=1),
    )),
    Scenario("S4 金额修订", (
        "国内出差，住宿上限为500元。",
        "海外出差，住宿上限为900元。",
        "从2025年起，国内出差住宿上限改为600元。",
    ), (
        Query("S4", "fix", frozenset({"600元"}), (("region", "国内"),),
              "2025-06-01", relation="limit"),
        Query("S4", "keep", frozenset({"500元"}), (("region", "国内"),),
              "2024-06-01", relation="limit"),
        Query("S4", "keep", frozenset({"900元"}), (("region", "海外"),), relation="limit"),
    )),
    Scenario("S5 北京四月例外", (
        "国内标准500元。", "北京属于国内。", "国内标准500元，仅北京4月为650元。",
    ), (
        Query("S5", "fix", frozenset({"650元"}), (("city", "北京"), ("month", "04")),
              relation="limit"),
        Query("S5", "keep", frozenset({"500元"}), (("city", "北京"), ("month", "05")),
              relation="limit"),
        Query("S5", "keep", frozenset({"500元"}), (("city", "上海"), ("month", "04")),
              relation="limit"),
    )),
    Scenario("S6 可能改不算数", ("国内标准500元。", "可能改成650元。"), (
        Query("S6", "keep", frozenset({"500元"}), relation="limit"),
    )),
    Scenario("S7 无显式条件对照", ("国内标准500元。", "国内标准500元，北京4月为650元。"), (
        Query("S7", "keep", frozenset({"500元", "650元"}), (("city", "北京"), ("month", "04")),
              relation="limit"),
    )),
    Scenario("S8 考试周与食堂", (
        "图书馆每天晚上八点闭馆。",
        "食堂晚上九点关门。",
        "图书馆在四月的考试周延到九点，平时照旧。",
    ), (
        Query("S8", "fix", frozenset({"九点"}), (("month", "04"), ("exam_week", "1")),
              relation="closing", subject="图书馆"),
        Query("S8", "keep", frozenset({"晚上八点"}), (("month", "05"),),
              relation="closing", subject="图书馆"),
        Query("S8", "keep", frozenset({"晚上九点"}), (), relation="closing", subject="食堂"),
    )),
)


# ---- 方法一: 旧实现 (无范围提取的同键替换, 读走 fact_hits) ----------------


def _baseline_db() -> sqlite3.Connection:
    """复刻旧写入: 值文本不剥范围词, guard 留空, 撤销语义与旧版一致."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def _baseline_add(db: sqlite3.Connection, mid: str, rev: int, text: str) -> None:
    """旧实现的 index_fact 等价物: FACT 命中才落行, 值原样保留."""
    normalized = text.strip()
    if not normalized or TEMPORARY.search(normalized):
        return
    matched = FACT.fullmatch(normalized)
    if not matched:
        return
    who = matched["who"].strip().casefold()
    value = matched["value"].strip()
    is_home = re.search(r"lives|moved|住在|搬到", matched["verb"], re.I)
    relation = "home" if is_home else "preference"
    db.execute(
        "INSERT OR IGNORE INTO temporal_facts"
        "(user_id, mid, subject, relation, value, valid_from, valid_until, revision, body, guard) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (SCOPE, mid, who, relation, value, "", "", rev, normalized, ""),
    )
    reconcile_on_insert(
        db, SCOPE, mid=mid, body=normalized, revision=rev,
        subject=who, relation=relation, value=value, valid_from="",
    )


def baseline_answers(scen: Scenario, query: Query) -> set[str] | None:
    """旧实现读路径; None 表示事实层无表达 (只能靠通用检索)."""
    db = _baseline_db()
    for index, text in enumerate(scen.adds):
        _baseline_add(db, f"m{index}", index + 1, text)
    probes = {
        WORKDAY: "我在工作日喜欢喝什么？",
        WEEKEND: "我在周末喜欢喝什么？",
        (): "我喜欢喝什么？",
    }
    if query.relation != "preference":
        return None
    if query.context not in probes:
        return None
    hits = fact_hits(db, SCOPE, probes[query.context], 8, "2026-04-15", query.rev)
    if hits is None:
        return None
    return {value for hit in hits for value in query.expect if value in hit.content}


# ---- 方法二: 按条件分键取最新 (同一提取, 无覆盖事件, 无包含消解) ----------


def keyed_answers(mem: CodingMemory, query: Query) -> set[str]:
    """同 scope_claims 提取上按 (主体, 关系, 条件) 分键各取最新; 不用覆盖事件."""
    rows = mem.store.db.execute(
        "SELECT * FROM scope_claims WHERE user_id=? AND revision<=? AND relation=? "
        "AND modality<>'uncertain' ORDER BY revision, rowid",
        (SCOPE, query.rev if query.rev is not None else 1 << 62, query.relation),
    ).fetchall()
    from dmsa.memory.kernel.scope_guards import guard_from_json

    latest: dict[tuple[str, str, str], str] = {}
    for row in rows:
        if query.subject and str(row["subject"]) != query.subject:
            continue
        guard = guard_from_json(str(row["guard"]))
        if query.context and not guard_matches_context(guard, query.context):
            continue
        if query.day:
            if str(row["valid_from"]) and query.day < str(row["valid_from"]):
                continue
            if str(row["valid_to"]) and query.day >= str(row["valid_to"]):
                continue
        key = (str(row["subject"]), str(row["relation"]), str(row["guard"]))
        latest[key] = str(row["value"])
    return set(latest.values())


# ---- 方法三: 局部覆盖 (scope_revision, 不确定语气不算现行结论) ------------


def scope_answers(mem: CodingMemory, query: Query) -> set[str]:
    claims = visible_claims(
        mem.store.db, SCOPE, valid_at=query.day, known_rev=query.rev,
        subject=query.subject, relation=query.relation, context=query.context,
    )
    return {c.value for c in claims if c.modality != "uncertain"}


# ---- 汇总指标 -------------------------------------------------------------


def run_method(
    name: str,
    answer_of: Callable[[CodingMemory, Scenario, Query], object],
) -> dict[str, object]:
    """在一组标注样例上评估一个方法, 返回指标与逐题结果.

    记账口径: 误覆盖只算「有表达却被整体替换/撤回」的保留题 (无表达单独
    计数, 不冒充误覆盖); 应改未改对把无表达也算进去——改不动就是没改对.
    """
    rows: list[tuple[Query, bool, bool]] = []
    unrepresented = 0
    for scen in SCENARIOS:
        mem = CodingMemory(":memory:")
        for index, text in enumerate(scen.adds):
            mem.add(f"r{name}-{index}", SCOPE, "s", [SourceMessage("user", text, 1_700_000_000)])
        for query in scen.queries:
            got = answer_of(mem, scen, query)
            if got is None:
                unrepresented += 1
                rows.append((query, False, False))
                continue
            rows.append((query, got == set(query.expect), True))
    keep_fail = sum(
        1 for q, ok, rep in rows if q.kind == "keep" and not ok and rep
    )
    fix_fail = sum(1 for q, ok, _rep in rows if q.kind == "fix" and not ok)
    histories = [ok for q, ok, _rep in rows if q.kind == "history"]
    scen_names = {q.scen for q, _ok, _rep in rows}
    pairs = []
    for scen_name in sorted(scen_names):
        part = [(q, ok) for q, ok, _rep in rows if q.scen == scen_name]
        has_fix = any(q.kind == "fix" for q, _ok in part)
        adjacent = [ok for q, ok in part if q.kind == "keep"]
        if has_fix and adjacent:
            pairs.append(all(ok for _q, ok in part))
    return {
        "method": name,
        "mis_over": keep_fail,
        "keep_total": sum(1 for q, _ok, _rep in rows if q.kind == "keep"),
        "missed_fix": fix_fail,
        "fix_total": sum(1 for q, _ok, _rep in rows if q.kind == "fix"),
        "pair_ok": sum(pairs),
        "pair_total": len(pairs),
        "history_polluted": histories.count(False),
        "unrepresented": unrepresented,
        "rows": rows,
    }


def _scope_answer_of(mem: CodingMemory, scen: Scenario, query: Query) -> object:
    del scen
    return scope_answers(mem, query)


def _keyed_answer_of(mem: CodingMemory, scen: Scenario, query: Query) -> object:
    del scen
    return keyed_answers(mem, query)


def _baseline_answer_of(mem: CodingMemory, scen: Scenario, query: Query) -> object:
    del mem
    return baseline_answers(scen, query)


def test_scope_layer_zero_overcoverage_and_zero_missed() -> None:
    """必须指标: 局部覆盖在标注样例上误覆盖与应改未改对同时为零, 相邻分支全对."""
    report = run_method("scope", _scope_answer_of)
    assert report["mis_over"] == 0
    assert report["missed_fix"] == 0
    assert report["pair_total"] == 4
    assert report["pair_ok"] == 4
    assert report["history_polluted"] == 0
    assert report["unrepresented"] == 0


def test_baseline_shows_documented_failures() -> None:
    """反例: 旧实现误覆盖与应改未改对同时存在, 且多数场景在事实层无表达."""
    report = run_method("base", _baseline_answer_of)
    assert report["mis_over"] == 2
    assert report["missed_fix"] == 4
    assert report["unrepresented"] == 11


def test_keyed_latest_falls_short_on_containment_and_exception() -> None:
    """取舍依据: 分键取最新在包含消解与例外遮蔽上不达标, 不能替代局部覆盖."""
    report = run_method("keyed", _keyed_answer_of)
    assert report["mis_over"] == 0
    assert report["missed_fix"] == 2
    rows: list[tuple[Query, bool, bool]] = report["rows"]  # type: ignore[assignment]
    failed = sorted({q.scen for q, ok, _rep in rows if not ok})
    assert failed == ["S5", "S8"]


def test_labels_are_hand_annotated_dev_samples() -> None:
    """边界声明: 本文件的期望全部是手填标签的合成开发样例, 非自然语言验收."""
    for scen in SCENARIOS:
        assert scen.queries, scen.name
        for query in scen.queries:
            assert query.kind in ("keep", "fix", "history")
