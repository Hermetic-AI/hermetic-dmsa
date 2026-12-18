"""核对检索轨迹的原因事件只绑定实际被拒的证据。"""

from dmsa.memory.kernel.search_trace import capture, mark, search


def test_reason_event_does_not_inherit_previous_snapshot() -> None:
    """前一步留下的候选不能被误记为本次拒绝对象。"""
    with capture() as traces, search():
        mark("recall", ["keep", "drop"])
        mark("filter", ["drop"], "relevance=miss")
        mark("delivery", ["keep"])

    assert [event.ids for event in traces[0]] == [
        ("drop", "keep"),
        ("drop",),
        ("keep",),
    ]
    assert traces[0][1].reason == "relevance=miss"
