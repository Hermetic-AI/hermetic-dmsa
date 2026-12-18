"""只读复算 03 专项记录。不调用装包、检索、预算函数或实验汇总函数。"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from dmsa.memory.coding.models import CodingMemoryError

ARMS = ("core_01_05", "core_03")
Row = dict[str, Any]


def ensure(ok: bool, name: str) -> None:
    """字段复算有差异时按用例中止。"""
    if not ok:
        raise CodingMemoryError("专项复算不一致 " + name)


def hash_data(data: object) -> str:
    """核对输入和池摘要。"""
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def cost(text: str) -> tuple[int, int]:
    """本批只有 ASCII、汉字与标点。"""
    extra = sum(1 for x in text if 0x4E00 <= ord(x) <= 0x9FFF)
    return len(text), (len(text.encode()) + extra + 3) // 4


def inspect_row(row: Row, arm: str) -> None:
    """从候选、命中原文与来源重新检查完整性和预算。"""
    case, s = row["case"], row[arm]
    name = case["name"] + " " + arm
    keys = {v[0]: k for k, v in s["source_ids"].items()}
    blocks = {}
    pool = []
    for (i, score), header in zip(s["pool"], s["pool_headers"], strict=True):
        cid = keys[i]
        text = case["texts"][i]
        mid = s["source_ids"][cid][1]
        prefix = f"[request={i} session=s message={mid} chars=0:{len(text)} role=user "
        ensure(header.startswith(prefix), name)
        blocks[cid] = header + text
        pool.append([cid, score, header, text])
    ensure(hash_data(pool) == s["pool_digest"], name)
    ensure(len(set(s["ids"])) == len(s["ids"]), name)
    ensure([blocks[cid] for cid in s["ids"]] == s["contents"], name)
    actual = [s["source_ids"][cid][0] for cid in s["ids"]]
    ensure(actual == s["whole"] and not (s["partial"] or s["invalid"]), name)
    chars, tokens = cost("\n\n".join(s["contents"]))
    ensure([chars, tokens] == [s["chars"], s["tokens"]], name)
    separate = [sum(cost(text)[i] for text in s["contents"]) for i in range(2)]
    ensure(separate == s["separate_cost"], name)
    ok = chars <= case["chars"] and tokens <= case["tokens"] and len(actual) <= case["top_k"]
    ensure(ok == s["budget_ok"], name)
    required = not actual if case["empty"] else all(i in actual for i in case["required"])
    ensure(required == s["required"], name)
    optional = all(i in actual for i in case["optional"]) if case["optional"] else None
    ensure(optional == s["optional"], name)
    for label, field in (("noise", "noise"), ("forbidden", "stale")):
        ensure(sorted(set(case[label]) & set(actual)) == s[field], name)
    valid = required and ok and not s["stale"]
    ensure(valid == s["within_required"] and (valid and not s["noise"]) == s["clean"], name)
    root = 0 if "feasible" in row else 2 if name.startswith(("edge/", "citation/")) else None
    ensure((root in actual and not required) == s["orphan"], name)
    if "feasible" in row:
        # 这里按必需项下界验证子集枚举的结论，行成本非负。
        c, t = cost("\n\n".join(blocks[keys[i]] for i in case["required"]))
        ensure(
            (case["top_k"] >= 3 and case["chars"] >= c and case["tokens"] >= t) == row["feasible"],
            name,
        )
        if arm == ARMS[1] and required:
            for removed, after in s["after_drop"].items():
                ensure(
                    0 not in after and int(removed) not in after and set(after) <= set(actual), name
                )


def verify(d: Row) -> None:
    """核对实际档位、去重、两侧同池及分组计数。"""
    ensure(d["official_score"] is None, "score")
    left, right = (d["policies"][arm] for arm in ARMS)
    ensure(left == {**right, "evidence_sets": 0} and right["evidence_sets"] == 1, "策略")
    http, module = d["http"], d["module"]
    ensure(hash_data([r["case"] for r in http]) == d["input_sha256"], "题单")
    signatures = set()
    for row in http + module:
        case = row["case"]
        if "feasible" not in row:
            signatures.add(
                hash_data([case[k] for k in ("texts", "query", "top_k", "chars", "tokens")])
            )
            for arm in ARMS:
                ensure(
                    row[arm]["features"]
                    == {
                        "scope_revision": 1,
                        "support_state": 1,
                        "evidence_sets": ARMS.index(arm),
                        "recheck": 0,
                        "source_span": 0,
                    },
                    case["name"],
                )
                ensure(len(row[arm]["hot_ms"]) == d["hot_repeats"], case["name"])
        for arm in ARMS:
            inspect_row(row, arm)
        ensure(
            row["same_pool"] and row[ARMS[0]]["pool_digest"] == row[ARMS[1]]["pool_digest"],
            case["name"],
        )
    ensure(len(signatures) == len(http), "去重")
    for group, summary in d["summary"].items():
        selected = [r for r in http + module if in_group(r, group)]
        ensure(len(selected) == summary["n"] == summary["same_pool"], group)
        for arm in ARMS:
            for key, value in summary[arm].items():
                if key.endswith("_n"):
                    count = sum(1 for r in selected if r["case"][key[:-2]])
                elif key != "hot_ms":
                    count = sum(1 for r in selected if r[arm][key])
                else:
                    continue
                ensure(count == value, group + key)
        for key, value in summary.items():
            if key.endswith("_paired"):
                field = key[:-7]
                counts = {"up": 0, "down": 0, "tie": 0}
                for r in selected:
                    if field in {"noise", "optional"} and not r["case"][field]:
                        continue
                    a, b = (bool(r[arm][field]) for arm in ARMS)
                    counts["tie" if a == b else "up" if b else "down"] += 1
                ensure(counts == value, group + key)


def in_group(row: Row, group: str) -> bool:
    """根据记录类型筛选，避免按表格位置划分。"""
    if "feasible" in row:
        return group in {"module", "module_possible" if row["feasible"] else "module_impossible"}
    category = row["case"]["name"].partition("/")[0]
    if category == "seen":
        return group == "seen"
    if group == "trip":
        return category not in {"citation", "edge", "gap", "budget", "amount"}
    return group == "synthetic" or (group == "citation" and category in {"citation", "edge"})


if __name__ == "__main__":
    report = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("results.json")
    verify(json.loads(report.read_bytes()))
