"""验证旧测试回归反馈只引用经过核对的原文。"""

from benchmarks.coding.regression_feedback import regression_feedback

NODE = "pkg/tests/test_ops.py::test_items"
SOURCE = "def test_items():\n    assert list(items([4], marker)) == [4]\n"
TRACE = """pkg/tests/test_ops.py:2: in test_items
    assert list(items([4], marker)) == [4]
pkg/ops.py:41: in items
    result = reducer(seed, item)
E   TypeError: bad seed
=========================== short test summary info ===========================
FAILED pkg/tests/test_ops.py::test_items - TypeError: bad seed
"""


def test_feedback_reports_historical_assertion_and_real_exception():
    report = regression_feedback(NODE, SOURCE, TRACE)
    assert report == {
        "node": NODE,
        "line": 2,
        "assertion": SOURCE.splitlines()[1].strip(),
        "observed": "TypeError: bad seed",
    }
    windows_trace = TRACE.replace("pkg/tests/test_ops.py:2", "pkg\\tests\\test_ops.py:2")
    assert regression_feedback(NODE, SOURCE, windows_trace.replace("\n", "\r\n")) == report


def test_feedback_abstains_for_mismatched_assertion_or_test():
    assert regression_feedback(NODE, SOURCE, TRACE.replace("[4]", "[5]")) is None
    assert regression_feedback(NODE, SOURCE, TRACE.replace("::test_items", "::test_other")) is None
    assert regression_feedback(NODE, SOURCE, TRACE + TRACE) is None


def test_feedback_rejects_unattributed_or_excessive_exception():
    assert regression_feedback(NODE, SOURCE, TRACE.replace("E   ", "    ")) is None
    assert regression_feedback(NODE, SOURCE, TRACE.replace("bad seed", "x" * 300)) is None
