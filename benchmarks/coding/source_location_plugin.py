"""历史 pytest 子进程插件，记录真实测试定义位置以及三个执行阶段的结果。"""

import inspect
import json
import os
from pathlib import Path


def pytest_collection_modifyitems(session, items):
    """从实际收集的 callable 读取定义，包括继承自其他模块的测试。"""
    origins = {}
    for item in items:
        obj = getattr(item, "obj", None)
        if not (inspect.ismethod(obj) or inspect.isfunction(obj)):
            continue
        fn = inspect.unwrap(obj)
        filename = inspect.getsourcefile(fn)
        if not filename:
            continue
        path = Path(filename).resolve()
        if path.is_relative_to(Path.cwd().resolve()):
            relative = path.relative_to(Path.cwd().resolve()).as_posix()
            origins[item.nodeid] = relative + "::" + fn.__qualname__
    session.config._dmsa_origins = origins


def pytest_runtest_logreport(report):
    """仅整项测试的 setup、call、teardown 都成功才记为旧绿测。"""
    _phases.setdefault(report.nodeid, {})[report.when] = (
        "xfail" if hasattr(report, "wasxfail") else report.outcome
    )


_phases: dict[str, dict[str, str]] = {}


def pytest_sessionfinish(session):
    """将观察结果写回发起这次运行的本地进程。"""
    origins = getattr(session.config, "_dmsa_origins", {})
    passed = {
        n: origins.get(n)
        for n, phases in _phases.items()
        if phases == dict.fromkeys(("setup", "call", "teardown"), "passed")
    }
    Path(os.environ["DMSA_HISTORICAL_RESULTS"]).write_text(json.dumps(passed), encoding="utf8")
