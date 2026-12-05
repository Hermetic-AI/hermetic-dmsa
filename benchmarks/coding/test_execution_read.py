"""将 Search 可见的历史测试节点在当前父版本重放，再补读可编辑的执行现场。"""

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from benchmarks.coding.public_cases import parent_test
from benchmarks.coding.public_replay import BUDGET
from benchmarks.coding.public_solver import STOP, excerpts, package_files
from dmsa.memory import SourceReader

_POINTER = re.compile(r"^historical_test=(\S+::\S+) PASSED @([a-f0-9]{64})$", re.M)


def pointer(root, evidence):
    """只解析投递给模型的链首指针，兼容旧 pytest 记录的临时目录前缀。"""
    if not evidence.startswith("[history-chain]\n"):
        return None
    found = _POINTER.findall(evidence.partition("[request=")[0])
    if len(found) != 1:
        return None
    node, receipt = found[0]
    path, _, name = node.removeprefix("src-tree/").partition("::")
    if parent_test(root, path) is None or not name:
        return None
    return path + "::" + name, receipt


def _run_probe(root, node, files, *, operations=False, operation=None, family=False):
    """在本地父版本收集测试执行行和调用边。"""
    root = root.resolve()
    path = node.partition("::")[0]
    if "::" not in node or parent_test(root, path) is None:
        return "invalid_node", {}, []
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp).resolve()
        ini, spec, output = (
            directory / name for name in ("pytest.ini", "spec.json", "result.json")
        )
        ini.write_text("[pytest]\n", encoding="utf8")
        spec.write_text(
            json.dumps(
                {"node": node, "files": sorted(files), "operation": operation, "family": family}
            ),
            encoding="utf8",
        )
        env = {
            **os.environ,
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_ADDOPTS": "",
            "PYTHONPATH": os.pathsep.join(
                map(str, (root / "src", root, Path(__file__).resolve().parent))
            ),
            "DMSA_PROBE_SPEC": str(spec),
            "DMSA_PROBE_RESULT": str(output),
            "DMSA_PROBE_OPERATIONS": str(directory / "operations.json"),
        }
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "executed_lines_plugin",
                    *(["-p", "operation_probe_plugin"] if operations else []),
                    "--rootdir",
                    str(root),
                    "-c",
                    str(ini),
                    "-q",
                    "--tb=no",
                    node,
                ],
                cwd=root,
                env=env,
                capture_output=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            return "timeout", {}, []
        if result.returncode or not output.is_file():
            return "test_failed_or_missing", {}, []
        report = json.loads(output.read_bytes())
        calls = (
            json.loads((directory / "operations.json").read_bytes()).get(node, [])
            if operations
            else []
        )
    return "observed", report, calls


def probe(root, node, files, *, observed_operations=None, operation=None):
    """运行父版本干净检出中的单个旧测试，核实三阶段通过且源码内容一致。"""
    root = root.resolve()
    status, report, calls = _run_probe(
        root, node, files, operations=observed_operations is not None, operation=operation
    )
    if status != "observed":
        return status, {}, []
    if report["outcomes"] != {node: dict.fromkeys(("setup", "call", "teardown"), "passed")}:
        return "no_exact_passing_node", {}, []
    observed_case = report["cases"].get(node, {"lines": {}, "edges": []})
    observed = {}
    for path, rows in observed_case["lines"].items():
        if path not in files:
            continue
        file = root / path
        if (
            not file.is_file()
            or file.resolve() != file.absolute()
            or file.read_text("utf8") != files[path]
        ):
            return "changed_source", {}, []
        observed[path] = rows
    if observed_operations is not None:
        observed_operations.update(calls)
    return ("observed" if observed else "no_package_lines"), observed, observed_case["edges"]


def probe_family(root, node, files):
    """仅接受同一测试的参数组，逐例核对三个阶段全绿以及快照源码。"""
    root = root.resolve()
    if not re.fullmatch(r"[\w./-]+\.py(?:::[A-Za-z_]\w*){1,2}", node):
        return "invalid_node", {}
    status, report, _ = _run_probe(root, node, files, family=True)
    if status != "observed":
        return status, {}
    cases = report["cases"]
    passed = dict.fromkeys(("setup", "call", "teardown"), "passed")
    if (
        len(cases) < 2
        or set(cases) != set(report["outcomes"])
        or any(
            key.partition("[")[0] != node or phases != passed
            for key, phases in report["outcomes"].items()
        )
    ):
        return "no_passing_family", {}
    for path in {p for case in cases.values() for p in case["lines"]}:
        file = root / path
        if (
            path not in files
            or file.resolve() != file.absolute()
            or not file.is_file()
            or file.read_text("utf8") != files[path]
        ):
            return "changed_source", {}
    return "observed", cases


def _prefix(item, fits):
    """保留测试窗口起始处的完整编号行。"""
    for count in range(len(item.lines), 0, -1):
        candidate = replace(item, lines=item.lines[:count])
        if fits(candidate.text):
            return candidate
    return None


def _visible_calls(query, files, seen, edges):
    """按已展示调用行与题面的重合、跨文件调用和独立调用处数排列被调方。"""
    terms = {w.removesuffix("s") for w in re.findall("[a-zA-Z]{3,}", query.lower())} - STOP
    targets = {}
    for path, line, dest, name in edges:
        if line not in seen.get(path, ()) or dest not in files:
            continue
        statement = files[path].splitlines()[line - 1].lower()
        key = (dest, name)
        sites = targets.setdefault(key, [])
        sites.append((sum(term in statement for term in terms), path != dest, path, line))
    for key, sites in sorted(
        targets.items(),
        key=lambda item: (
            -max(s[0] for s in item[1]),
            -any(s[1] for s in item[1]),
            -len(item[1]),
            item[0],
        ),
    ):
        yield key, sorted((path, line) for _, _, path, line in sites)


def traced_reads(root, package, query, evidence, baseline, tok):
    """在同一预算保留测试片段，优先补上真实执行、与题面有关的未展示代码。"""
    origin = pointer(root, evidence)
    test = next((r for r in baseline if r and r.path.startswith(("tests/", "test/"))), None)
    audit = {"node": origin[0] if origin else None, "receipt": origin[1] if origin else None}
    if not origin or not test:
        return baseline, {**audit, "status": "no_historical_test"}
    files = package_files(root, package)
    seen = {
        p: set(map(int, re.findall(r"^(\d+)\|", text, re.M)))
        for p, text in excerpts(root, query, package).items()
    }
    if any(r and r is not test for r in baseline):
        return baseline, {**audit, "status": "implementation_already_supplied"}
    claims = re.findall(
        r"^historical_operation=(\S+) @([a-f0-9]{64})$", evidence.partition("[request=")[0], re.M
    )
    if claims and (len(claims) != 1 or claims[0][1] != origin[1]):
        return baseline, {**audit, "status": "operation_source_mismatch"}
    operation = claims[0][0] if claims else None
    status, hits, edges = probe(root, origin[0], files, operation=operation)
    if operation:
        audit["operation"] = operation
    audit.update(status=status, executed=hits, call_edges=edges)
    if not hits:
        return baseline, audit

    def size(text):
        return len(tok.encode(text).ids)

    short = _prefix(test, lambda s: size(s) <= BUDGET // 3)
    if short is None:
        return baseline, {**audit, "status": "test_exceeds_reserve"}
    reader = SourceReader(files)
    observed = {path: set(rows) for path, rows in hits.items()}

    def read(target=None):
        return reader.read(
            query,
            "",
            seen,
            token_count=lambda body: size(short.text + "\n" + body),
            max_tokens=BUDGET,
            executed_lines=observed,
            target=target,
        )

    routed = read()
    if routed:
        audit["route"] = "query_on_executed_line"
    else:
        for target, callers in _visible_calls(query, files, seen, edges):
            routed = read(target)
            if routed:
                audit.update(route="visible_call_to_unseen_callee", caller_sites=callers)
                break
    if routed is None:
        return baseline, {**audit, "status": "no_new_matching_line"}
    first = _prefix(test, lambda s: size(s + "\n" + routed.text) <= BUDGET)
    return [first, routed], {**audit, "status": "delivered", "implementation": routed.symbol}
