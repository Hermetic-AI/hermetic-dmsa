"""根因链抽取: 失败节点、堆栈帧、修改点与引入版本的确定性拼装与缺证留空。"""

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.root_cause import root_cause_note

FAILURE = (
    "FAILED tests/pkg/test_api.py::test_open - assert None == 1\n"
    "Traceback (most recent call last):\n"
    '  File "tests/pkg/test_api.py", line 7, in test_open\n'
    "    assert open_item() == 1\n"
    '  File "pkg/api.py", line 12, in open_item\n'
    "    return backend.load()\n"
)
INTRO = "regressed since v1.2.3; first bad commit is fix of loading order"


def row(cid, text, role="tool"):
    return (cid, 1.0, {"role": role, "text": text})


def test_full_chain_with_missing_change():
    note = root_cause_note([row("c1", FAILURE + "\n" + INTRO)], "[history-chain]\nentry=missing\n")
    assert "failure=tests/pkg/test_api.py::test_open FAILED @c1" in note
    assert "frames=pkg/api.py::open_item @c1" in note
    assert "change=missing" in note
    assert "introduced=v1.2.3 @c1" in note


def test_change_taken_from_history_chain_entry():
    note = root_cause_note(
        [row("c1", FAILURE)],
        "[history-chain]\nentry=pkg/api.py::open_item @c9\nimplementation=missing\n",
    )
    assert "change=pkg/api.py::open_item @c9" in note
    assert "frames=pkg/api.py::open_item @c1" in note
    assert "introduced=missing" in note


def test_no_failure_yields_no_note():
    assert root_cause_note([row("c1", "2 passed in 0.1s")]) == ""
    assert root_cause_note([row("c1", INTRO, role="assistant")]) == ""


def test_failed_node_without_traceback_leaves_frames_missing():
    note = root_cause_note([row("c1", "FAILED tests/x.py::test_y - AssertionError")])
    assert "failure=tests/x.py::test_y FAILED @c1" in note
    assert "frames=missing" in note
    assert "introduced=missing" in note


def test_note_reaches_evidence_pack(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(history_chain=2))
    mem.add(
        "1",
        "u",
        "s",
        [
            SourceMessage("tool", FAILURE + "\n" + INTRO),
            SourceMessage("assistant", "def open_item():\n    return 1\n"),
        ],
    )
    hits = mem.search("open_item load assert", "u", 10)
    assert any("[root-cause]" in h.content for h in hits)
    mem.close()
