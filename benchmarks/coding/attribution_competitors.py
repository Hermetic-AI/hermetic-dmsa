"""跨系统归因审计的竞品侧（goal 提示词 P1-B; D5 未授权时全部如实记 skipped）.

本审计只主张**字段级的补丁↔测试绑定**, 与 BPMA / AuditEval 的记录级 provenance 查询
是不同层级（边界声明见 :mod:`benchmarks.coding.attribution_audit`）。本模块负责:

- 探测四个竞品（Mem0、Zep、Letta、A-MEM）在本机能不能跑, 每个系统的状态只能是
  ``ran`` 或 ``skipped``（附原因）—— 原因写具体: 包不可导入、有没有本地源码克隆、
  审计虚拟环境 ``.venv-audit/`` 在不在;
- 绑定正确率与覆盖率**分开报**: 没跑的系统两项都是 ``None``, 不记 0、不手写结果冒充;
- 联网安装只在显式授权（``--allow-install`` 且给出 pip 规格）时发生。包名不写死在
  代码里 —— 由授权的人在命令行给出, 避免把猜测固化进仓库。

全部确定性、不调模型; ``official_score`` 恒为 null。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.coding.attribution_audit import CASES, EXTRA_CASES, run_case
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

COMPETITORS: tuple[tuple[str, str], ...] = (
    ("mem0", "mem0"),
    ("zep", "zep"),
    ("letta", "letta"),
    ("a-mem", "a_mem"),
)
AUDIT_VENV = ".venv-audit"


class CompetitorEnvError(DMSAError):
    """竞品审计环境未授权或规格不合法; 不得在未授权时发起安装."""


def probe(projects_dir: Path | None = None, repo_root: Path | None = None) -> list[dict[str, Any]]:
    """逐个竞品探测可运行性; 返回 ran / skipped 与具体原因。"""
    root = repo_root or Path.cwd()
    venv = root / AUDIT_VENV
    rows: list[dict[str, Any]] = []
    for system, module in COMPETITORS:
        clone = projects_dir / system if projects_dir is not None else None
        try:
            importable = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            importable = False
        reasons = []
        if not importable:
            reasons.append("包不可导入（本项目虚拟环境未安装）")
        if not venv.exists():
            reasons.append(f"审计虚拟环境 {AUDIT_VENV}/ 不存在（D5 未授权联网安装）")
        if clone is not None and not clone.exists():
            reasons.append("本机也没有源码克隆")
        rows.append(binding_row(system, importable and venv.exists(), "；".join(reasons)))
    return rows


def binding_row(system: str, runnable: bool, reason: str = "") -> dict[str, Any]:
    """一个系统的绑定指标行: 没跑的系统两项指标都是 None。"""
    return {
        "system": system,
        "status": "ran" if runnable else "skipped",
        "reason": reason,
        # 没有实测数字之前两项都是 None —— 「能跑」不等于「测到了」。
        "binding_rate": None,
        "coverage": None,
    }


def install_commands(venv: Path, specs: Sequence[str]) -> list[list[str]]:
    """建审计虚拟环境并安装给定 pip 规格的命令清单（只构造, 不执行）。"""
    if not specs or any(not spec.strip() for spec in specs):
        raise CompetitorEnvError("install requires at least one non-empty pip spec")
    python = (
        venv
        / ("Scripts" if sys.platform == "win32" else "bin")
        / ("python.exe" if sys.platform == "win32" else "python")
    )
    return [
        [sys.executable, "-m", "venv", str(venv)],
        [str(python), "-m", "pip", "install", *specs],
    ]


def ensure_env(venv: Path, specs: Sequence[str], *, allow_install: bool) -> list[list[str]]:
    """未授权时拒绝安装并返回空清单; 授权时返回待执行命令（由调用方执行）。"""
    if not allow_install:
        raise CompetitorEnvError(
            "D5 未授权: 不联网安装竞品依赖。授权后用 --allow-install 并给出 --pip-spec。"
        )
    return install_commands(venv, specs)


def cross_report(
    projects_dir: Path | None = None, repo_root: Path | None = None, *, extra: bool = True
) -> dict[str, Any]:
    """本系统跑反例集 + 竞品探测, 生成跨系统审计报告。"""
    cases = [run_case(case) for case in (*CASES, *(EXTRA_CASES if extra else ()))]
    cards = sum(case["n_cards"] for case in cases)
    correct = sum(case["n_correct"] for case in cases)
    truth = sum(len(case["ground_truth"]) for case in cases)
    covered = truth - sum(len(case["missing_bindings"]) for case in cases)
    competitors = probe(projects_dir, repo_root)
    ours = binding_row("hermetic-dmsa", True)
    ours.update(
        binding_rate=(correct / cards) if cards else None,
        coverage=(covered / truth) if truth else None,
        n_cases=len(cases),
        n_generated_cards=cards,
        n_correct_cards=correct,
        extra_cases=extra,
    )
    return {
        "official_score": None,
        "boundary": (
            "只主张字段级的补丁↔测试绑定；与 BPMA / AuditEval (Vidrih 2026, Zenodo 21654958) "
            "的记录级五类 provenance 查询不同层级，不可混同。"
        ),
        "purpose": "跨系统归因审计（goal 提示词 P1-B）",
        "systems": [ours, *competitors],
        "n_ran": 1 + sum(1 for row in competitors if row["status"] == "ran"),
        "caveats": (
            "竞品没跑时绑定正确率与覆盖率都是 None, 不记 0; 没有手写结果冒充竞品输出。"
            "本系统数字与 attribution_audit 同一口径（relaxed, 含追加反例）。"
        ),
        "cases": cases,
    }


def main() -> None:
    """按命令行生成跨系统审计报告; 安装路径只在授权时放行。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--projects", type=Path, default=None, help="本地源码克隆目录")
    parser.add_argument("--allow-install", action="store_true", help="D5 授权后才可使用")
    parser.add_argument("--pip-spec", action="append", default=[], help="pip 安装规格, 可重复")
    args = parser.parse_args()
    if args.allow_install:
        commands = ensure_env(Path.cwd() / AUDIT_VENV, args.pip_spec, allow_install=True)
        LOG.warning(
            "audit env install authorised but not executed by this entry point",
            commands=commands,
        )
    if args.output.exists():
        raise CompetitorEnvError(f"refuse to overwrite existing result: {args.output}")
    payload = cross_report(args.projects.resolve() if args.projects else None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "cross attribution audit written",
        output=str(args.output),
        n_ran=payload["n_ran"],
        skipped=[row["system"] for row in payload["systems"] if row["status"] == "skipped"],
    )


if __name__ == "__main__":
    main()
