"""在已收集测试的函数调用栈内观察最外层标准库复制操作。"""

import copy
import inspect
import json
import os
import re
import sys
from pathlib import Path

import pytest

_OPERATIONS = {
    copy.copy.__code__: "shallow:copy.copy",
    copy.deepcopy.__code__: "deep:copy.deepcopy",
}


def active_copy(frame, test_code):
    """返回从真实测试发起的最外层复制操作及其实参类型。"""
    outer = None
    while frame is not None and frame.f_code is not test_code:
        if frame.f_code in _OPERATIONS:
            outer = frame
        frame = frame.f_back
    if frame is None or outer is None:
        return set()
    operation = _OPERATIONS[outer.f_code]
    kind = type(outer.f_locals[outer.f_code.co_varnames[0]])
    names = [t.__module__ + "." + t.__qualname__ for t in kind.__mro__[:6] if t is not object]
    labels = {operation + "@" + name for name in names if re.fullmatch(r"[\w.]{1,128}", name)}
    return labels or {operation}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """按实际代码对象识别调用，排除夹具、框架以及递归复制中的内部操作。"""
    fn = inspect.unwrap(item.obj) if hasattr(item, "obj") else None
    test_code = getattr(fn, "__code__", None)
    calls = set()

    def profile(frame, event, arg):
        if event != "call" or frame.f_code not in _OPERATIONS:
            return
        calls.update(active_copy(frame, test_code))

    previous = sys.getprofile()
    try:
        sys.setprofile(profile)
        yield
    finally:
        sys.setprofile(previous)
    observed = getattr(item.config, "_dmsa_operations", {})
    if calls:
        observed[item.nodeid] = sorted(calls)
    item.config._dmsa_operations = observed


def pytest_sessionfinish(session):
    """输出逐节点观测，调用方另外核对该测试三阶段的结果。"""
    path = Path(os.environ["DMSA_PROBE_OPERATIONS"])
    path.write_text(json.dumps(getattr(session.config, "_dmsa_operations", {})), encoding="utf8")
