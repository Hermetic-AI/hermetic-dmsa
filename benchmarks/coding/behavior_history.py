"""在冻结父版本的第一父祖先中寻找可重放的行为差异，保留失败和缺失记录。"""

import ast
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from itertools import pairwise
from pathlib import Path

from benchmarks.coding.public_cases import checkout, git, independent_tests, parent_test
from dmsa.errors import DMSAError

DRIVER = Path(__file__).with_name("sender_probe.py")
DEPTHS = (0, 1, 2, 4, 8, 16, 32)


def observe(root):
    """每次用新解释器从检出导入包，错误不能被解释为零次回调。"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(DRIVER.resolve()), str(root.resolve())],
        cwd=root,
        capture_output=True,
        timeout=15,
    )
    if result.returncode:
        lines = result.stderr.decode("utf8", "replace").strip().splitlines()
        raise DMSAError("probe process failed: " + (lines[-1][:240] if lines else "no diagnostic"))
    try:
        data = json.loads(result.stdout)
    except (ValueError, UnicodeError) as exc:
        raise DMSAError("probe produced no valid observation") from exc
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("callbacks"), dict)
        or not data["callbacks"]
    ):
        raise DMSAError("probe omitted callback observations")
    return data


def anchored(root, node):
    """核对历史测试中同一个 Signal 实例确实注册、发送并断言结果。"""
    path, _, name = node.partition("::")
    code = parent_test(root, path)
    if not code or not re.fullmatch(r"test_\w+", name):
        return False
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return False
    funcs = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == name]
    if len(funcs) != 1:
        return False
    lists, instances = set(), set()
    receivers, connected = {}, {}
    sent = set()
    for stmt in funcs[0].body:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            var = stmt.targets[0].id
            if var in lists or var in receivers or var in instances:
                return False
            if isinstance(stmt.value, ast.List) and not stmt.value.elts:
                lists.add(var)
            elif (
                isinstance(stmt.value, ast.Call)
                and ast.unparse(stmt.value.func) == "blinker.Signal"
            ):
                instances.add(var)
        elif isinstance(stmt, ast.FunctionDef) and len(stmt.body) == 1 and len(stmt.args.args) == 1:
            body = stmt.body[0]
            if isinstance(body, ast.Expr) and isinstance(body.value, ast.Call):
                fn = body.value.func
                if (
                    isinstance(fn, ast.Attribute)
                    and fn.attr == "append"
                    and ast.unparse(fn.value) in lists
                    and [ast.unparse(a) for a in body.value.args] == [stmt.args.args[0].arg]
                ):
                    receivers[stmt.name] = ast.unparse(fn.value)
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            fn = call.func
            if isinstance(fn, ast.Attribute) and (signal := ast.unparse(fn.value)) in instances:
                if (
                    fn.attr == "connect"
                    and call.args
                    and (receiver := ast.unparse(call.args[0])) in receivers
                    and any(k.arg == "sender" for k in call.keywords)
                ):
                    connected[signal] = receivers[receiver]
                elif fn.attr == "send" and signal in connected and call.args:
                    sent.add(connected[signal])
        elif isinstance(stmt, ast.Assert):
            if any(
                re.fullmatch(r"len\(" + re.escape(name) + r"\) == [1-9]\d*", ast.unparse(stmt.test))
                for name in sent
            ):
                return True
        else:
            return False
    return False


def eligible(repo, query):
    """本地执行器仅支持明确涉及发送者身份的公开 API。"""
    return bool(
        repo.name == "blinker"
        and re.search(r"\bsenders?\b", query, re.I)
        and re.search(r"\bidentity\b", query, re.I)
        and re.search(r"\b(restore|regression|regressed)\b", query, re.I)
    )


def _signature(sample):
    data = sample.get("observation", {})
    return (data.get("callbacks"), data.get("keys")) if data else None


def reference(samples):
    """要求父版与邻近老版一致，且更早的两个采样点复现相同的另一种外部行为。"""
    if (
        len(samples) < 4
        or not _signature(samples[0])
        or _signature(samples[0]) != _signature(samples[1])
    ):
        return None
    states = samples[0]["observation"]["callbacks"]
    for left, right in pairwise(samples[2:]):
        value = _signature(left)
        if value and value == _signature(right) and value[0] != states:
            return left
    return None


def discover(repo, parent, node):
    """只从未修父提交向过去遍历。出处测试须在每个采样点通过，探针结果须可重复。"""
    chain = git(repo, "rev-list", "--first-parent", "--max-count=33", parent).decode().splitlines()
    samples = []
    for depth in DEPTHS:
        if depth >= len(chain):
            continue
        revision = chain[depth]
        row = {"depth": depth, "revision": revision}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            checkout(repo, revision, root)
            if not anchored(root, node):
                row["status"] = "missing_test_anchor"
            elif independent_tests(repo, revision, root, [node])[0] != 0:
                row["status"] = "historical_test_not_green"
            else:
                try:
                    first = observe(root)
                    if first == observe(root):
                        row.update(status="repeated", observation=first)
                    else:
                        row["status"] = "unstable"
                except (DMSAError, subprocess.TimeoutExpired) as exc:
                    row.update(status="probe_unavailable", detail=str(exc)[:350])
        samples.append(row)
    audit = {
        "node": node,
        "recipe_sha256": hashlib.sha256(DRIVER.read_bytes()).hexdigest(),
        "samples": samples,
    }
    older = reference(samples)
    if not older:
        return audit, None
    base = samples[0]
    audit.update(reference=older["revision"], parent=base["revision"])
    return audit, (older, base)


def receipt(node, comparison, *, include_keys):
    """把查到的回调计数和实际函数返回关系写成数据记录，不读取历史修复源码。"""
    older, base = comparison
    old, now = older["observation"], base["observation"]
    lines = [
        "[behavior-replay v1]",
        "subject=sender identity",
        "action=Signal.connect+Signal.send",
        "test=" + node,
        "probe=" + hashlib.sha256(DRIVER.read_bytes()).hexdigest(),
        "reference=" + older["revision"],
        "current=" + base["revision"],
    ]
    if include_keys and old.get("keys") and now.get("keys"):
        lines.append(f"helpers={old['helper']} {now['helper']}")
    for label, value in old["examples"].items():
        if now["examples"].get(label) == value:
            lines.append(f"example={label} {value}")
    for k in old["callbacks"]:
        lines.append(f"{k} callbacks {old['callbacks'][k]} {now['callbacks'][k]}")
    if include_keys and old.get("keys") and now.get("keys"):
        for kind, relation in (
            ("int", "equal_distinct"),
            ("str", "equal_distinct"),
            ("object", "same"),
        ):
            key = kind + "." + relation
            lines.append(f"{key} helper.return {old['keys'][key]} {now['keys'][key]}")
    return "\n".join(lines)


def check_outcome(root, expected):
    """用公共接口检查候选补丁，任一输入对的回调数偏离参照就给出实测值。"""
    actual = observe(root)["callbacks"]
    if actual.keys() != expected.keys():
        raise DMSAError("probe did not measure all input relations")
    return ", ".join(
        f"{key} expected {n} callback(s), got {actual[key]}"
        for key, n in expected.items()
        if actual[key] != n
    )
