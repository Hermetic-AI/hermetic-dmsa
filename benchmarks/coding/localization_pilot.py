"""位置补读四组在预试验题上的供给侧实测（goal 提示词 P0-E; 确定性, 不调模型）.

只回答供给侧的问题: 同一份 ``BUDGET`` 个 token 的补读额度, 四种花法各自让多少道题的
「可编辑范围包含参考修复」发生变化。读的是与机制预试验同一批题、同一份记忆证据
（规则版交付的窗口前全文）与同一版检出, 结论可以直接对照预试验回执。

- 四组见 :mod:`benchmarks.coding.localization_arms`;
- 另报 ``gold_position`` 一行上限诊断: 位置由程序从参考修复推出（所在的最内层函数或
  类）, **不是人工标注** —— 它回答「位置给对时, 现有定位器能否把修复行读进可编辑范围」。

纪律: 参考修复只作诊断, 不排除其他等价解法; 「可表达」只说明编辑表面够得着, 不说明
模型能解对。无关编辑量要知道模型实际改了哪些行, 本诊断不调模型, 如实记 ``None``;
耗时没有量, 同样记 ``None``。全部确定性, ``official_score`` 恒为 null。
"""

from __future__ import annotations

import argparse
import ast
import json
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from benchmarks.coding.edit_surface_oracle import _hunk_verdicts, gold_hunks
from benchmarks.coding.localization_arms import (
    ARMS,
    REFERENCE_ARM,
    checkout_view,
    localize,
)
from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.pilot_memory import scope, user_id
from benchmarks.coding.pilot_plan import repo_path
from benchmarks.coding.pilot_prepare import TOP_K, load_items
from benchmarks.coding.pilot_supply import DELIVERY_CHARS, conditions_of
from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_replay import BUDGET, codec
from benchmarks.coding.public_solver import package_files
from benchmarks.coding.solver_delivery import delivery_text
from dmsa.memory import CodingMemory
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

GOLD_POSITION = "gold_position"
BASELINE = "baseline"
REPORTED = (BASELINE, *ARMS, GOLD_POSITION)


def scope_owners(code: str) -> list[tuple[int, int, str]]:
    """源码里每个函数 / 类的 (首行, 末行, 限定名); 解析不了返回空。"""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    found: list[tuple[int, int, str]] = []

    def walk(node: ast.AST, parent: str) -> None:
        for child in ast.iter_child_nodes(node):
            owner = parent
            if isinstance(child, (ast.ClassDef, ast.FunctionDef)):
                owner = f"{parent}.{child.name}" if parent else child.name
                found.append(
                    (
                        min([child.lineno, *(d.lineno for d in child.decorator_list)]),
                        child.end_lineno or child.lineno,
                        owner,
                    )
                )
            walk(child, owner)

    walk(tree, "")
    return found


def gold_targets(
    files: Mapping[str, str], hunks: Sequence[tuple[str, int, int]]
) -> tuple[list[tuple[str, str]], list[str]]:
    """每个编辑目标 hunk 所在的最内层 (路径, 限定名), 去重保序; 给不出目标的 hunk 单列.

    模块级改动（文件顶部、函数之间）没有所属作用域, 不猜位置, 记进 missing。
    """
    targets: list[tuple[str, str]] = []
    missing: list[str] = []
    for path, start, length in hunks:
        if path not in files:
            continue
        owners = [row for row in scope_owners(files[path]) if row[0] <= start <= row[1]]
        if not owners:
            missing.append(f"{path}:{start}+{length}")
            continue
        _, _, owner = min(owners, key=lambda row: row[1] - row[0])  # 最内层 = 行区间最短
        if (path, owner) not in targets:
            targets.append((path, owner))
    return targets, missing


def _merged(shown: Mapping[str, set[int]], reads: Sequence[Any]) -> dict[str, set[int]]:
    """已展示行加上补读行之后的可编辑范围。"""
    grown = {path: set(lines) for path, lines in shown.items()}
    for item in reads:
        grown.setdefault(item.path, set()).update(range(item.first, item.first + len(item.lines)))
    return grown


def _verdict(
    hunks: Sequence[tuple[str, int, int]], editable: set[str], shown: Mapping[str, set[int]]
) -> dict[str, Any]:
    """可编辑范围对参考修复的覆盖: 全部编辑目标 hunk 都够得着才算可表达。"""
    verdicts = [
        verdict
        for verdict in _hunk_verdicts(list(hunks), editable, shown)
        if verdict["kind"] != "test_or_other"
    ]
    ok = sum(1 for verdict in verdicts if verdict["expressible"])
    return {
        "editable_hunks": len(verdicts),
        "expressible_hunks": ok,
        "expressible": bool(verdicts) and ok == len(verdicts),
        "unexpressible": [verdict["hunk"] for verdict in verdicts if not verdict["expressible"]],
    }


def first_hit(reads: Sequence[Any], hunks: Sequence[tuple[str, int, int]]) -> int | None:
    """第一段与参考修复相交的补读是第几段（零起）; 没有为 None。

    插入 hunk（长度 0）按锚点算: 插入点前后任一行被读到就算相交, 与可表达性判定同口径。
    """
    for index, item in enumerate(reads):
        got = set(range(item.first, item.first + len(item.lines)))
        if any(
            path == item.path
            and got & (set(range(start, start + length)) if length else {start, start + 1})
            for path, start, length in hunks
        ):
            return index
    return None


def rules_evidence(memory: CodingMemory, index: int, item: dict[str, Any]) -> str:
    """规则版交付的窗口前全文: 与机制预试验 ``rules`` 臂同一段正文、尚未截窗。"""
    repo_name = str(item["case"]["repo"])
    hits = memory.search(str(item["case"]["query"]), user_id(index), TOP_K, repo=repo_name)
    conditions = conditions_of(memory, scope(index, repo_name), [str(hit.id) for hit in hits])
    text, _ = delivery_text(
        hits, enabled=True, conditions_by_id=conditions, budget_chars=DELIVERY_CHARS
    )
    return text


def task_row(item: dict[str, Any], repo: Path, evidence: str, tokenizer: Any) -> dict[str, Any]:
    """一道题在各位置补读臂下的可表达性（基线面 → 加补读之后）。"""
    case = item["case"]
    package, query = str(case["repo"]), str(case["query"])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, str(case["revision"]), root)
        files = package_files(root, package)
        shown = checkout_view(root, package, query)
        hunks = gold_hunks(repo, case)
        targets, missing = gold_targets(files, hunks)
        rows: dict[str, Any] = {}
        for arm in REPORTED:
            if arm == BASELINE:
                reads, audit, tokens, text = (), {}, 0, ""
            else:
                supply = localize(
                    REFERENCE_ARM if arm == GOLD_POSITION else arm,
                    root,
                    package,
                    query,
                    evidence,
                    tokenizer,
                    labels=targets if arm == GOLD_POSITION else (),
                )
                reads, audit, tokens, text = supply.reads, supply.audit, supply.tokens, supply.text
            rows[arm] = {
                "tokens": tokens,
                "reads": len(reads),
                "read_ranges": [
                    f"{part.path}::{part.symbol}@{part.first}+{len(part.lines)}" for part in reads
                ],
                "audit": audit,
                "first_hit_read": first_hit(reads, hunks),
                "text_chars": len(text),
                **_verdict(hunks, set(files), _merged(shown, reads) if reads else shown),
            }
    return {
        "repo": package,
        "task": str(case["task"]),
        "revision": str(case["revision"]),
        "gold_hunks": len(hunks),
        "evidence_chars": len(evidence),
        "gold_targets": [f"{path}::{symbol}" for path, symbol in targets],
        "gold_targets_missing": missing,
        "arms": rows,
    }


def summarize(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """按臂汇总: 可表达题数、可表达 hunk 数、有补读的题数与用掉的 token。"""
    summary: dict[str, dict[str, Any]] = {}
    for arm in REPORTED:
        picked = [row["arms"][arm] for row in rows]
        summary[arm] = {
            "expressible_tasks": sum(1 for part in picked if part["expressible"]),
            "expressible_hunks": sum(part["expressible_hunks"] for part in picked),
            "editable_hunks": sum(part["editable_hunks"] for part in picked),
            "tasks_with_reads": sum(1 for part in picked if part["reads"]),
            "tasks_first_hit": sum(1 for part in picked if part["first_hit_read"] is not None),
            "tokens": sum(part["tokens"] for part in picked),
        }
    return summary


def run(
    exp: Path, receipts_path: Path, labs: list[Path], *, tag: str, tokenizer: Any
) -> dict[str, Any]:
    """对预试验的全部题跑一遍位置补读供给侧; 记忆库必须是准备阶段落盘的那一份。"""
    db = exp / f"memory-{tag}.sqlite"
    if not db.exists():
        raise PilotError(f"memory db for tag {tag} not found: prepare the pilot first")
    items = load_items(receipts_path)
    memory = CodingMemory(db)
    try:
        rows = [
            task_row(
                item,
                repo_path(labs, str(item["case"]["repo"])),
                rules_evidence(memory, index, item),
                tokenizer,
            )
            for index, item in enumerate(items)
        ]
    finally:
        memory.close()
    return {
        "official_score": None,
        "purpose": "位置补读四组的供给侧实测（goal 提示词 P0-E）",
        "budget_tokens": BUDGET,
        "tag": tag,
        "n_tasks": len(rows),
        "by_arm": summarize(rows),
        "tasks": rows,
        "caveats": (
            "gold_position 的位置由程序从参考修复推出, 是上限诊断, 不是人工标注; "
            "可表达只说明编辑表面够得着参考修复, 不说明模型能解对, 也不排除其他等价解法; "
            "无关编辑量与耗时没有量, 不在此报告。本地代理指标。"
        ),
    }


def main() -> None:
    """按命令行跑位置补读供给侧并落盘 JSON; 结果文件已存在则拒绝覆盖。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exp", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, required=True)
    parser.add_argument("--lab", type=Path, action="append", required=True)
    parser.add_argument("--tag", default="1213")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise PilotError(f"refuse to overwrite existing result: {args.output}")
    tokenizer = codec()
    payload = run(
        args.exp.resolve(),
        args.receipts.resolve(),
        [lab.resolve() for lab in args.lab],
        tag=args.tag,
        tokenizer=tokenizer,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info("localization pilot written", output=str(args.output), by_arm=payload["by_arm"])


if __name__ == "__main__":
    main()
