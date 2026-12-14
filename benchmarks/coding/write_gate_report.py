"""写入门控拒绝分布报表：把常驻计数器里的准入判定汇总成各 reason 的占比。

为什么需要它：门控是一次性的，判定原因只随返回值丢给调用方就消失，治理不了
「被拒绝了多少、各占多少」。:func:`dmsa.memory.coding.admission.observe` 把每次判定
记进 ``dmsa.write.admission.<reason>`` 计数器，本模块只读这些计数器（或一份离线
导出的注册表 JSON），输出各 reason 的计数与占比、总拒绝率，并把未知 reason 单列，
不用 0 冒充缺失。计数器是进程内累积的本地代理观测，不是全量历史库统计，
``official_score`` 恒为 null。
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.admission import (
    COUNTER_PREFIX,
    REASON_EMPTY,
    REASON_NOISE,
    REASON_REDUNDANT,
    REASONS,
)
from dmsa.observability.logging import get_logger
from dmsa.observability.metrics import get_registry

LOG = get_logger(__name__)
REJECTED = (REASON_EMPTY, REASON_NOISE, REASON_REDUNDANT)


def distribution(counters: Mapping[str, float]) -> dict[str, Any]:
    """把准入计数器归一成拒绝分布；分母为空时比率为 None。"""
    known = {reason: float(counters.get(COUNTER_PREFIX + reason, 0.0)) for reason in REASONS}
    unknown = {
        name: float(value)
        for name, value in counters.items()
        if name.startswith(COUNTER_PREFIX) and name[len(COUNTER_PREFIX) :] not in REASONS
    }
    total = sum(known.values()) + sum(unknown.values())
    rejected = sum(known[reason] for reason in REJECTED)
    return {
        "official_score": None,
        "n_decisions": total,
        "reasons": known,
        "reason_rates": {
            reason: (count / total if total else None) for reason, count in known.items()
        },
        "n_rejected": rejected,
        "rejection_rate": rejected / total if total else None,
        "unknown_reasons": unknown,
    }


def registry_counters() -> dict[str, float]:
    """从全局 metrics 注册表读取准入判定计数器的当前值。"""
    export = get_registry().export()
    return {
        item["name"]: float(item["value"])
        for item in export["counters"]
        if str(item["name"]).startswith(COUNTER_PREFIX)
    }


def load_counters(path: Path) -> dict[str, float]:
    """读取离线导出的注册表 JSON（``export()`` 结构或平铺计数器字典）。"""
    try:
        payload = json.loads(path.read_text("utf8"))
    except (OSError, ValueError) as exc:
        raise DMSAError(f"cannot read registry export: {path}") from exc
    if isinstance(payload, dict) and isinstance(payload.get("counters"), list):
        return {
            str(item["name"]): float(item["value"])
            for item in payload["counters"]
            if str(item["name"]).startswith(COUNTER_PREFIX)
        }
    if isinstance(payload, dict):
        return {str(k): float(v) for k, v in payload.items() if str(k).startswith(COUNTER_PREFIX)}
    raise DMSAError(f"registry export has unexpected shape: {path}")


def replay_manifest(path: Path, workdir: Path) -> dict[str, Any]:
    """把清单里的证据与噪声写进临时记忆库，回放门控判定并返回拒绝分布。

    写入形态固定并如实声明：每条证据/噪声各一次 ``Add``、各自独立 session，
    证据用 user 消息、噪声用 assistant 消息。这只是门控在该语料上的行为，
    不代表任何真实平台的写入负载。回放前会清空全局计数器。
    """
    from benchmarks.coding.dataset import load_manifest, task_objects

    get_registry().reset()
    memory = CodingMemory(workdir / "db")
    n_evidence = n_noise = 0
    for index, task in enumerate(task_objects(load_manifest(path))):
        memory.add(f"ev-{index}", "u", f"task-{index}", [SourceMessage("user", task.evidence)])
        n_evidence += 1
        for offset, item in enumerate(task.distractors):
            memory.add(
                f"no-{index}-{offset}",
                "u",
                f"noise-{index}-{offset}",
                [SourceMessage("assistant", str(item["text"]))],
            )
            n_noise += 1
    return {
        "manifest": str(path),
        "write_shape": "每条证据/噪声各一次 Add、独立 session；证据 user 消息、噪声 assistant 消息",
        "n_evidence_writes": n_evidence,
        "n_noise_writes": n_noise,
        **distribution(registry_counters()),
    }


def main() -> None:
    """命令行入口：回放清单或读注册表导出，输出拒绝分布。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry-json", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--workdir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    if args.manifest:
        workdir = args.workdir or Path(tempfile.mkdtemp(prefix="dmsa-write-gate-"))
        report = {"purpose": "写入门控拒绝分布", **replay_manifest(args.manifest, workdir)}
    else:
        counters = (
            load_counters(args.registry_json) if args.registry_json else registry_counters()
        )
        report = {
            "purpose": "写入门控拒绝分布",
            "inputs": {"counters": dict(counters)},
            **distribution(counters),
        }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    LOG.info("write gate distribution built", n_decisions=report["n_decisions"])


if __name__ == "__main__":
    main()
