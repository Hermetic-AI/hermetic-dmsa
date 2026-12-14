"""四子项逐题净增报表：把消融回执按两臂配对差重算「救回 / 带坏 / 无变化」。

为什么需要它：``docs/note/dev-status-eval-and-next-steps-1208.md`` 第五节要求按
Relevant/Noisy × Bug/Feature 四个子项输出逐题净增（救回题数 − 带坏题数），但现有结果
文件里没有这张表。消融回执（budget-ablation 结果文件的 ``rows``）能按（题、噪声、重复）
做两臂配对差，回执本身不带 ``kind``，kind→题 的映射在语料文件
:mod:`benchmarks.coding.chain_cases` 的 PILOT / CONFIRMATION 里。配对聚合在
:mod:`benchmarks.coding.slice_net_gain_pairing`。本模块只读现有结果文件重算，不做任何
生成或判分，不修改任何已有结果文件；请求的对比口径在数据里缺失时只输出诊断（缺哪段
数据），不硬造数字。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.coding.slice_net_gain_pairing import pair_contrast
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

DATA_GAPS = (
    "消融回执的每个臂都携带历史证据，数据里不存在「有记忆 vs 无记忆」的两臂对照；"
    "本口径是证据/输出预算与装包的两臂差，不是记忆开关对照。",
    "oracle 队列（markupsafe / itsdangerous / cattrs）与消融回执的仓集合"
    "（boltons / humanize / marshmallow / tenacity）不重叠，oracle 标注无法并入本表。",
    "independent-cohort.json 是另一队列的 baseline vs dmsa（适用性过滤开关）对照"
    "（8 配对、2026-12-04 模型），不在本口径内。",
    "每个子项只有 2 题 × 2 重复，n 过小，不做显著性检验。",
    "pass 在语义中性扰动下也会翻转，逐题净增必须连同噪声底对照一起读。",
)


def corpus_kind_map() -> dict[tuple[str, str], str]:
    """从语料文件 chain_cases 的 PILOT / CONFIRMATION 读取 kind→（仓、题）映射。"""
    from benchmarks.coding.chain_cases import CONFIRMATION, PILOT

    mapping: dict[tuple[str, str], str] = {}
    for corpus in (PILOT, CONFIRMATION):
        for project, by_kind in corpus.items():
            for kind, tasks in by_kind.items():
                for task in tasks:
                    mapping[(project, task[:7])] = kind
    return mapping


def load_rows(path: Path) -> list[dict[str, Any]]:
    """读结果文件里的回执行；文件缺失、JSON 损坏或没有回执行时抛出 DMSAError。"""
    if not path.is_file():
        raise DMSAError(f"result file not found: {path}")
    try:
        data = json.loads(path.read_text("utf8"))
    except json.JSONDecodeError as exc:
        raise DMSAError(f"invalid JSON in result file {path}: {exc}") from exc
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise DMSAError(f"no receipt rows in result file: {path}")
    return rows


def build(
    pairs: list[tuple[Path, str, str]],
    kind_map: dict[tuple[str, str], str],
    *,
    noise_floor_arms: tuple[str, ...] = (),
    caveats: tuple[str, ...] = (),
) -> dict[str, Any]:
    """按（结果文件、基线臂、候选臂）清单重算报表；缺失口径进入 diagnostics。"""
    if not pairs:
        raise DMSAError("no contrast pairs given")
    files: dict[Path, list[dict[str, Any]]] = {}
    for path, _, _ in pairs:
        if path not in files:
            files[path] = load_rows(path)
    contrasts = []
    unavailable = []
    unmapped_keys = []
    for path, baseline, arm in pairs:
        role = "noise_floor_control" if arm in noise_floor_arms else "candidate"
        block = pair_contrast(
            files[path], baseline, arm, kind_map, input_file=path.as_posix(), role=role
        )
        if "unavailable_reason" in block:
            unavailable.append(
                {
                    "input_file": path.as_posix(),
                    "baseline": baseline,
                    "arm": arm,
                    "reason": block["unavailable_reason"],
                }
            )
            continue
        contrasts.append(block)
        for item in block["unmapped_questions"]:
            unmapped_keys.append({"input_file": path.as_posix(), **item})
    inputs = [
        {
            "file": path.as_posix(),
            "rows": len(rows),
            "arms": dict(sorted(Counter(str(r["arm"]) for r in rows).items())),
            "models": sorted({str(r["model"]) for r in rows if r.get("model")}),
            "repeats": dict(sorted(Counter(str(r["repeat"]) for r in rows).items())),
        }
        for path, rows in files.items()
    ]
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "四子项（Relevant/Noisy × Bug/Feature）逐题净增：消融回执两臂配对差重算",
        "scope": "只读现有结果文件重算；不生成、不判分、不修改任何已有结果文件",
        "basis": {
            "comparison": "两臂配对差：同题、同噪声、同重复下候选臂相对基线臂",
            "pair_key": ["project", "task", "noise", "repeat"],
            "primary_metric": "pass",
            "metrics": {
                "pass": "整题通过（目标测试通过且旧用例不回归），即 goal 口径的整题成绩",
                "first_complete": "首轮输出是否完整",
                "applicable": "编辑是否可应用（edit_status == edited）",
            },
            "question_rule": "题级净 = 各重复 delta 之和；>0 improved，<0 worsened，=0 unchanged",
            "outcome_labels": {
                "per_repeat": ["rescued", "harmed", "unchanged"],
                "per_question": ["improved", "worsened", "unchanged"],
            },
        },
        "kind_map": {
            "source": "benchmarks/coding/chain_cases.py（PILOT + CONFIRMATION 语料）",
            "entries": {
                f"{project}/{prefix}": kind
                for (project, prefix), kind in sorted(kind_map.items())
            },
        },
        "inputs": sorted(inputs, key=lambda item: item["file"]),
        "contrasts": contrasts,
        "diagnostics": {
            "status": "net_gain_computed" if contrasts else "diagnostic_only",
            "computed_contrasts": len(contrasts),
            "unavailable_contrasts": unavailable,
            "unmapped_kind_keys": unmapped_keys,
            "data_gaps": list(DATA_GAPS),
        },
        "caveats": list(caveats),
    }


def _parse_pair(spec: str) -> tuple[Path, str, str]:
    """解析 PATH=BASE->ARM 形式的对比声明；格式不对抛出 DMSAError。"""
    path_text, sep, rest = spec.partition("=")
    baseline, sep2, arm = rest.partition("->")
    if not sep or not sep2 or not path_text or not baseline or not arm:
        raise DMSAError(f"invalid --pair spec (want PATH=BASE->ARM): {spec}")
    return Path(path_text), baseline, arm


def main() -> None:
    """命令行入口：读结果文件回执并写出新的四子项逐题净增报表。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", action="append", required=True, help="PATH=BASE->ARM，可重复")
    parser.add_argument("--noise-floor-arms", default="", help="逗号分隔的噪声底对照臂名")
    parser.add_argument("--caveat", action="append", default=[], help="附加口径说明，可重复")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    pairs = [_parse_pair(spec) for spec in args.pair]
    noise_floor = tuple(name for name in args.noise_floor_arms.split(",") if name)
    payload = build(
        pairs,
        corpus_kind_map(),
        noise_floor_arms=noise_floor,
        caveats=tuple(args.caveat),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "slice net gain written",
        output=str(args.output),
        contrasts=len(payload["contrasts"]),
        status=payload["diagnostics"]["status"],
    )


if __name__ == "__main__":
    main()
