"""条件必须可比、有来源，冲突或预测不会被提升。"""

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.packing import select_evidence
from dmsa.memory.kernel.observations import condition_notes, parse_observations


def test_denial_withdrawal_and_later_confirmation_through_search(tmp_path):
    from dmsa.memory import AsOf

    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1))

    def add(key, text, session="s"):
        mem.add(key, "u", session, [SourceMessage("tool", text)])

    def observed(hits):
        return [h.content for h in hits if "[observed " in h.content]

    def current():
        return observed(mem.search("cache price bug 价格", "u", 10))

    add("1", "单租户价格正常")
    add("2", "未出现跨租户读错价格")
    assert not current()
    add("3", "已确认：跨租户读错价格")
    assert any("已确认：跨租户读错价格" in h.split("]\n")[-2] for h in current())
    add("4", "撤回之前的跨租户读错价格报告，是误报。", "other")
    assert current()
    add("5", "撤回之前的跨租户读错价格报告，是误报。")
    assert not current()
    assert observed(mem.search_as_of("cache price bug 价格", "u", 10, AsOf(revision=3)).hits)
    add("6", "实测跨租户读错价格")
    assert current()
    mem.close()


def test_criteria_change_and_unranked_retraction(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1))
    mem.add(
        "1",
        "u",
        "s",
        [
            SourceMessage("tool", line)
            for line in (
                "metric=price cache=off expected=100 actual=100",
                "metric=price cache=on expected=120 actual=100",
                "单租户价格正常",
                "跨租户读错价格",
            )
        ],
    )
    numerical = {r["id"]: 1.0 for r in mem.store.rows("u") if "metric=" in r["text"]}
    assert not condition_notes(mem.store, "u", numerical, None, 1)
    seeds = {r["id"]: 1.0 for r in mem.store.rows("u")}
    assert condition_notes(mem.store, "u", seeds, None, 1)
    mem.add("2", "u", "s", [SourceMessage("user", "撤回上一条故障报告")])
    assert not condition_notes(mem.store, "u", seeds, None, 1)
    mem.close()


def test_unlabelled_price_reports_reach_normal_search(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1, slot_packing=1))
    mem.add(
        "r",
        "u",
        "s",
        [
            SourceMessage("user", "cache price bug"),
            SourceMessage("tool", "单租户正常，跨租户读错价格"),
        ],
    )
    hits = mem.search("cache price bug 价格", "u", 6)
    assert any(
        "[observed " in h.content and "单租户正常" in h.content and "跨租户读错价格" in h.content
        for h in hits
    )
    assert not any("[observed " in h.content for h in mem.search("price feature", "u", 6))
    mem.close()


def test_grounded_assertions_abstain_on_conflicts_and_extra_axes(tmp_path):
    assert not parse_observations("maybe metric=price tenant=cross expected=1 actual=2")
    assert not parse_observations('File "price.py", line 12, in lookup')
    assert not parse_observations("assert price(tenant='cross') == 10")
    assert not parse_observations("assert price(tenant='cross') == 10  # actual=11")[0].passed
    mem = CodingMemory(tmp_path / "db")
    lines = [
        "metric=price tenant=one env=prod expected=1 actual=1",
        "metric=price tenant=many env=dev expected=1 actual=2",
    ]
    mem.add("r", "u", "s", [SourceMessage("tool", line) for line in lines])

    def notes():
        ranks = {r["id"]: 1.0 for r in mem.store.rows("u")}
        return condition_notes(mem.store, "u", ranks, None, 1.0)

    assert not notes()
    mem.add("2", "u", "s", [SourceMessage("tool", lines[1].replace("dev", "prod"))])
    assert notes()
    mem.add("3", "u", "s", [SourceMessage("tool", lines[0].replace("actual=1", "actual=2"))])
    assert not notes()
    mem.close()


def test_budgeted_slot_selection_uses_delivered_items_only():
    rows = [
        (key, score, {"text": body, "paths": "", "session_id": "s"})
        for key, score, body in [
            ("a", 1.0, "trigger"),
            ("b", 0.96, "same context"),
            ("c", 0.93, "location"),
            ("d", 0.91, "passed"),
        ]
    ]
    slots = {
        k: frozenset({s})
        for k, s in zip("abcd", ["trigger", "trigger", "location", "validation"], strict=True)
    }
    selected = select_evidence(
        rows, 3, SearchPolicy(per_session_limit=6), lambda k, *_: k != "c", slots=slots
    )
    assert [r[0] for r in selected] == ["a", "d", "b"]


def test_existing_messages_backfill_and_scope_cleanup(tmp_path):
    path = tmp_path / "legacy"
    policy = SearchPolicy(observation_weight=1)
    mem = CodingMemory(path, policy=policy)
    mem.add(
        "a",
        "u",
        "s",
        [SourceMessage("tool", "单租户价格正常"), SourceMessage("user", "跨租户读错价格")],
    )
    with mem.store.db:
        mem.store.db.execute("DROP TABLE observation_sources")
        mem.store.db.execute("DELETE FROM metadata WHERE key='observation_sources_v1'")
    mem.close()
    for _ in range(2):
        mem = CodingMemory(path, policy=policy)
        assert any("[observed " in h.content for h in mem.search("修复 跨租户 单租户 价格", "u", 5))
        assert mem.store.db.execute("SELECT count(*) FROM observation_sources").fetchone()[0] == 2
        mem.close()
    mem = CodingMemory(path, policy=policy)
    mem.delete_scope("u")
    assert mem.store.db.execute("SELECT count(*) FROM observation_sources").fetchone()[0] == 0
    mem.close()


def test_retraction_resolves_original_instead_of_last(tmp_path):
    from dmsa.memory import AsOf

    mem = CodingMemory(tmp_path / "memory", policy=SearchPolicy(observation_weight=1))
    try:

        def add(key, text, role="tool", session="s"):
            mem.add(key, "u", session, [SourceMessage(role, text)])

        def notes(query="price cache bug", rev=None):
            hits = (
                mem.search_as_of(query, "u", 20, AsOf(revision=rev)).hits
                if rev
                else mem.search(query, "u", 20)
            )
            return [h for h in hits if "[observed " in h.content]

        add("1", "单租户价格正常")
        add("2", "跨租户读错价格")
        assert len(notes("bug 跨租户 价格")) == 2
        add("3", "我没有撤回跨租户读错价格的报告", "user")
        assert len(notes("bug 跨租户 价格")) == 2
        for i, line in enumerate(
            (
                "metric=price cache=off expected=100 actual=100",
                "metric=price cache=on expected=100 actual=120",
                "metric=latency mode=cold expected=5 actual=9",
                "metric=latency mode=warm expected=5 actual=5",
            )
        ):
            add("n" + str(i), line, session="metrics")

        def contains(metric, rev=None):
            return any(
                f"metric={metric}" in h.content.split("[observed ", 1)[1].split("]", 1)[0]
                for h in notes(metric + " bug", rev)
            )

        assert contains("price")
        assert contains("latency")
        add("other", "撤回 metric=price cache=on expected=100", "user", session="other")
        add("ambiguous", "撤回一条报价记录", "user", session="metrics")
        assert contains("price")
        assert contains("latency")
        add(
            "4",
            "撤回 metric=price cache=on expected=100 actual=120 这条观测",
            "user",
            session="metrics",
        )
        assert not contains("price")
        assert contains("latency")
        assert contains("price", rev=7)
        target = next(
            r["id"] for r in mem.store.rows("u") if r["text"].startswith("metric=latency mode=cold")
        )
        add("5", "撤回 @" + target, "user", session="metrics")
        assert not contains("latency")
    finally:
        mem.close()


def test_unknown_and_repeated_previous_withdrawals_preserve_unrelated_records(tmp_path):
    mem = CodingMemory(tmp_path / "memory", policy=SearchPolicy(observation_weight=1))
    try:

        def add(key, text):
            mem.add(key, "u", "s", [SourceMessage("user", text)])

        def notes(metric):
            return [
                h
                for h in mem.search(metric + " bug", "u", 20)
                if "[observed " in h.content
                and f"metric={metric}" in h.content.split("[observed ", 1)[1].split("]", 1)[0]
            ]

        for i, metric in enumerate(("price", "latency")):
            add(str(2 * i), f"metric={metric} mode=one expected=1 actual=1")
            add(str(2 * i + 1), f"metric={metric} mode=two expected=1 actual=2")
        add("a", "撤回 metric=other mode=one expected=1.")
        assert notes("latency")
        add("b", "撤回上一条")
        add("c", "撤回上一条")
        assert not notes("latency")
        assert notes("price")
    finally:
        mem.close()
