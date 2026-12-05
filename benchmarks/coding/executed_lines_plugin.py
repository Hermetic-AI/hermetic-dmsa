"""收集指定父版本测试的 call 阶段实际执行过的包内行号。"""

import inspect
import json
import os
import sys
from pathlib import Path

import pytest
from operation_probe_plugin import active_copy


def legacy_symbol(frame):
    """在没有 co_qualname 的 Python 3.10 上按代码对象核对实际定义类。"""
    code = frame.f_code
    receiver = frame.f_locals.get(code.co_varnames[0]) if code.co_argcount else None
    cls = receiver if isinstance(receiver, type) else type(receiver)
    for base in cls.__mro__:
        method = vars(base).get(code.co_name)
        if isinstance(method, (classmethod, staticmethod)):
            method = method.__func__
        if inspect.isfunction(method) and method.__code__ is code:
            return method.__qualname__
    return code.co_name


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_call(item):
    """只接受精确节点与白名单文件，保存并恢复解释器原有的追踪器。"""
    root = Path.cwd().resolve()
    config = item.config
    spec = json.loads(Path(os.environ["DMSA_PROBE_SPEC"]).read_bytes())
    node = item.nodeid.partition("[")[0] if spec.get("family") else item.nodeid
    if node != spec["node"]:
        yield
        return
    names = {os.path.normcase(str(root / path)): path for path in spec["files"]}
    lines = {}
    edges = set()
    operation = spec.get("operation")
    test_code = getattr(inspect.unwrap(getattr(item, "obj", None)), "__code__", None)

    def trace(frame, event, arg):
        if event != "call":
            return None
        path = names.get(os.path.normcase(frame.f_code.co_filename))
        if path is None or (operation and operation not in active_copy(frame, test_code)):
            return None
        hits = lines.setdefault(path, set())
        caller = frame.f_back
        if caller is not None:
            parent = names.get(os.path.normcase(caller.f_code.co_filename))
            if parent is not None:
                symbol = getattr(frame.f_code, "co_qualname", None) or legacy_symbol(frame)
                edges.add((parent, caller.f_lineno, path, symbol.replace(".<locals>.", ".")))

        def record_line(frame, event, arg):
            if event == "line":
                hits.add(frame.f_lineno)
            return record_line

        return record_line

    previous = sys.gettrace()
    try:
        sys.settrace(trace)
        yield
    finally:
        sys.settrace(previous)
        cases = getattr(config, "_dmsa_cases", {})
        cases[item.nodeid] = {
            "lines": {p: sorted(rows) for p, rows in sorted(lines.items()) if rows},
            "edges": sorted(edges),
        }
        config._dmsa_cases = cases


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """记录整项测试的结局，跳过、预期失败和未执行均不能提供可采纳的观测。"""
    report = (yield).get_result()
    phases = getattr(item.config, "_dmsa_phases", {})
    phases.setdefault(item.nodeid, {})[report.when] = (
        "xfail" if hasattr(report, "wasxfail") else report.outcome
    )
    item.config._dmsa_phases = phases


def pytest_sessionfinish(session):
    """记录所有节点的阶段结果，供主进程核对节点唯一性。"""
    cases = getattr(session.config, "_dmsa_cases", {})
    receipt = {"outcomes": getattr(session.config, "_dmsa_phases", {}), "cases": cases}
    Path(os.environ["DMSA_PROBE_RESULT"]).write_text(json.dumps(receipt), encoding="utf8")
