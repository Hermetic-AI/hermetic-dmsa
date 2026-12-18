"""题面结构复核，包括评测框架默认比较范围之外的字段。"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any

from controls import Checks

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.factors import ALLOWED_SEARCH_FIELDS, single_factor
from benchmarks.memory_api.spec import CaseSpec, digest, load_cases


def checksum(path: Path) -> str:
    """按原始文件字节计算摘要。"""
    return sha256(path.read_bytes()).hexdigest()


def _no_duplicate(items: list[tuple[str, Any]]) -> dict[str, Any]:
    """阻止同一个对象用后写的键覆盖先写的键。"""
    obj = dict(items)
    if len(obj) != len(items):
        raise MemoryApiCaseError("JSON 含重复键")
    return obj


def inspect_json(path: Path) -> None:
    """逐行检查，禁止静默丢弃重复键或空行。"""
    for line in path.read_text(encoding="utf8").splitlines():
        json.loads(line, object_pairs_hook=_no_duplicate)


def differences(left: Any, right: Any, prefix: str = "") -> list[str]:
    """从请求头到最后一条消息递归比较，保留每条不同字段的路径。"""
    if type(left) is not type(right):
        return [prefix]
    if isinstance(left, dict):
        result = []
        for key in sorted(left.keys() | right.keys()):
            label = f"{prefix}.{key}"
            if key not in left or key not in right:
                result.append(label)
            else:
                result.extend(differences(left[key], right[key], label))
        return result
    if isinstance(left, (tuple, list)):
        result = []
        for i in range(max(len(left), len(right))):
            label = f"{prefix}[{i}]"
            if i >= min(len(left), len(right)):
                result.append(label)
            else:
                result.extend(differences(left[i], right[i], label))
        return result
    return [] if left == right else [prefix]


def compare(case: CaseSpec) -> tuple[bool, list[str]]:
    """按完整请求核对受控变量，纯换序也必须保留全部请求属性。"""
    lhs, rhs = case.left, case.right
    paths = differences(asdict(lhs), asdict(rhs))
    if not paths:
        return case.relation == "stable", paths
    if case.relation == "stable":
        return False, paths
    if lhs.adds == rhs.adds:
        if len(paths) != 1:
            return False, paths
        field = paths[0].split(".")[-1]
        return ".request." in paths[0] and field in ALLOWED_SEARCH_FIELDS, paths
    if lhs.searches != rhs.searches:
        return False, paths
    if len(lhs.adds) != len(rhs.adds):
        short, long = sorted((lhs.adds, rhs.adds), key=len)
        return len(long) == len(short) + 1 and short == long[:-1], paths
    if Counter(map(digest, lhs.adds)) == Counter(map(digest, rhs.adds)):
        return True, paths
    return len(paths) == 1 and paths[0].endswith(".content"), paths


def inspect_cases(path: Path, checks: Checks) -> tuple[list[CaseSpec], dict[str, list[str]]]:
    """核对样本总量、精确配对和重复题。"""
    inspect_json(path)
    cases = load_cases(path)
    families = Counter(case.family for case in cases)
    checks.check("size", path.name, len(cases) == 120 and len(families) == 12, str(families))
    seen: set[str] = set()
    changed: dict[str, list[str]] = {}
    for case in cases:
        left, right = case.left, case.right
        fingerprint = digest(sorted((digest(asdict(left)), digest(asdict(right)))))
        checks.check("unique_pair", case.case_id, fingerprint not in seen)
        seen.add(fingerprint)
        basic = single_factor(left, right)
        checks.check("framework_single", case.case_id, bool(basic["single"]))
        exact, fields = compare(case)
        checks.check("full_single", case.case_id, exact, str(fields))
        changed[case.case_id] = fields
    return cases, changed
