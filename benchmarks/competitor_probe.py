"""竞品可运行性探测：只记录依赖与凭据是否具备，不产生任何对比数字。

为什么只做探测：竞品对照需要各自的 SDK 与付费凭据，本仓库的既有约定是缺依赖就如实记为
skipped（见 :mod:`benchmarks.coding.holdout_mem0`）。本模块不调用任何外部服务，只读
``importlib`` 的可导入性与环境变量是否存在；环境变量只记录布尔值，不记录任何密钥内容。
候选模块名逐个写入结果，避免"探测了什么"不可复核。
"""

from __future__ import annotations

import argparse
import json
import os
from importlib import util
from pathlib import Path
from typing import Any

from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

# 竞品 -> (候选模块名, 运行时必需的凭据环境变量)
COMPETITORS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "mem0": (("mem0",), ("OPENAI_API_KEY",)),
    "zep": (("zep_python", "zep"), ("ZEP_API_KEY",)),
    "letta": (("letta", "letta_client"), ("LETTA_API_KEY",)),
    "a_mem": (("a_mem", "amem"), ("OPENAI_API_KEY",)),
}


def _importable(module: str) -> bool:
    """模块是否可被定位；非法模块名按不可导入处理。"""
    try:
        return util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def probe(name: str, modules: tuple[str, ...], credentials: tuple[str, ...]) -> dict[str, Any]:
    """探测单个竞品：可导入的候选模块、凭据是否就绪、最终状态与原因。"""
    importable = [module for module in modules if _importable(module)]
    env_present = {key: bool(os.environ.get(key)) for key in credentials}
    if not importable:
        status = "skipped"
        reason = "候选模块均不可导入：依赖未安装"
    elif not all(env_present.values()):
        status = "skipped"
        missing = sorted(key for key, present in env_present.items() if not present)
        reason = "依赖可导入但缺少凭据环境变量：" + ", ".join(missing)
    else:
        status = "not_run"
        reason = "依赖与凭据均就绪，但本轮没有实现该竞品的对照臂，未运行"
    return {
        "modules_tried": list(modules),
        "importable_modules": importable,
        "required_env_present": env_present,
        "status": status,
        "reason": reason,
        "metrics": None,
    }


def run(output: Path) -> dict[str, Any]:
    """探测全部竞品并写入结果文件。"""
    competitors = {
        name: probe(name, modules, credentials)
        for name, (modules, credentials) in COMPETITORS.items()
    }
    payload: dict[str, Any] = {
        "purpose": "竞品对照的可运行性探测（依赖与凭据），不产生对比数字",
        "scope": "仅探测本项目虚拟环境与当前进程环境变量；未调用任何外部服务",
        "competitors": competitors,
        "skipped": sorted(name for name, row in competitors.items() if row["status"] == "skipped"),
        "note": "metrics 全部为 null：没有运行任何竞品检索，不存在可比数字",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    LOG.info("competitor probe written", output=str(output), skipped=len(payload["skipped"]))
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.output.resolve())
