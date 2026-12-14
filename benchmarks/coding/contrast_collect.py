"""批量采集 revert / 二次修复链上的真实 pytest 回执，扩写对照语料缓存。

P0 第 10 项采集半程：``contrast_chains`` 挖出真实 revert / 二次修复链后，``contrast_runs``
在临时 worktree 里逐 sha 真实运行候选 check，把 pytest 输出原文按既有回执约定（check
判定行 + 汇总行，单 ``revision`` 相位）写入 ``historical-tests/<repo>/<sha>.json``。
既有回执文件绝不覆盖（同 sha 直接复用），不删改既有结果。

采集失败（依赖漂移、收集错误、超时）记入 errors，不写回执、不伪造判定。所有数字是
本地代理指标（official_score 恒为 null）。
"""

from __future__ import annotations

import argparse
import json
import sys
from functools import partial
from pathlib import Path
from typing import Any

from benchmarks.coding.contrast_chains import find_chains, select_checks
from benchmarks.coding.contrast_runs import (
    blob_of,
    history,
    receipt_content,
    run_shas,
    write_receipt,
)
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

CAVEATS = (
    "判定行是采集器在临时 worktree 真实运行 pytest 的输出原文（check 判定行 + 汇总行），"
    "不合成、不改写",
    "既有回执文件绝不覆盖：同 sha 已有回执直接复用，不删改既有结果",
    "批量回执为单 revision 相位（该真实提交上的判定），不合成 task 相位",
    "XFAIL 记 FAILED、XPASS 记 PASSED、纯 SKIPPED 的 check 不入回执",
    "二次修复为 revert 后触碰同一测试文件的后续提交（最多 3 个），语义以真实判定翻转为准",
    "浅克隆历史截断处不追链；共享 venv 下跑不动的 check 记 errors，不写回执",
    "official_score 恒为 null，全部数字为本地代理指标",
)


def collect(
    lab: Path,
    python: str,
    repos: list[str] | None = None,
    limit: int = 0,
    timeout: int = 120,
    dry_run: bool = False,
) -> dict[str, Any]:
    """挖链、补采缺失回执并汇总；dry_run 只列链与候选 check 不执行。"""
    cache = lab / "historical-tests"
    source = lab / "sources"
    chains_out: list[dict[str, Any]] = []
    runs_out: list[dict[str, Any]] = []
    written: list[str] = []
    kept: list[str] = []
    errors: list[dict[str, Any]] = []
    for repo_dir in sorted(p for p in source.iterdir() if p.is_dir()):
        if repos and repo_dir.name not in repos:
            continue
        try:
            commits, files = history(repo_dir)
        except DMSAError as error:
            errors.append({"repo": repo_dir.name, "error": str(error)[:200]})
            continue
        chains = find_chains(repo_dir.name, commits, files.get)
        if limit:
            chains = chains[:limit]
        wanted: dict[str, set[str]] = {}
        for chain in chains:
            checks = list(select_checks(chain, partial(blob_of, repo_dir)))
            chains_out.append(
                {
                    "repo": chain.repo,
                    "revert_sha": chain.revert_sha,
                    "original_sha": chain.original_sha,
                    "shas": list(chain.shas),
                    "test_files": list(chain.test_files),
                    "checks": checks,
                }
            )
            if dry_run or not checks:
                continue
            for sha in chain.shas:
                wanted.setdefault(sha, set()).update(checks)
        for sha in sorted(wanted):
            target = cache / repo_dir.name / f"{sha}.json"
            if target.exists():
                kept.append(str(target))
                continue
            results, errs = run_shas(
                repo_dir, [sha], sorted(wanted[sha]), python, timeout
            )
            errors.extend({"repo": repo_dir.name, **item} for item in errs)
            for ran_sha, record in sorted(results.items()):
                content = receipt_content(record["states"], record["output"])
                write_receipt(target, content)
                written.append(str(target))
                runs_out.append(
                    {
                        "repo": repo_dir.name,
                        "sha": ran_sha,
                        "states": dict(sorted(record["states"].items())),
                        "receipt": str(target),
                    }
                )
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "真实 revert / 二次修复链批量采集对照语料回执",
        "requirement": "P0：判别器与四臂消融的语料前提；验证指标 groups_contrast_available",
        "basis": "链挖掘 contrast_chains（纯确定性）；判定输出为真实 pytest 运行原文",
        "python": python,
        "chains": chains_out,
        "runs": runs_out,
        "receipts_written": sorted(set(written)),
        "receipts_kept": sorted(set(kept)),
        "errors": errors,
        "caveats": list(CAVEATS),
    }


def main() -> None:
    """按命令行采集 revert / 二次修复链回执并写出汇总。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--repos", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--list", action="store_true", help="只列链与候选 check")
    args = parser.parse_args()
    payload = collect(
        args.lab.resolve(),
        args.python,
        [r for r in args.repos.split(",") if r] or None,
        args.limit,
        args.timeout,
        dry_run=args.list,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "contrast collect written",
        output=str(args.output),
        chains=len(payload["chains"]),
        written=len(payload["receipts_written"]),
    )


if __name__ == "__main__":
    main()
