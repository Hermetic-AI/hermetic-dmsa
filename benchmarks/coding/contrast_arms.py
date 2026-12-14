"""区分力消融（B3）的判别侧预检：臂3 能区分对 vs 臂4 同源等长不能区分对。

B3 四臂的整题净增（臂3 − 臂4，solver 侧）需要模型评测重跑，仍未做；本模块只做判别侧
区分力预检：从对照语料的真实判定行构造两类证据对——臂3 = 同一 check 判定相反的两行
（能区分两个解释），臂4 = 同一 check 同状态的两行（同源、不能区分），字符长度差 ≤5%
（沿用 oracle-gate 的等长口径）——每对各自走完整 ``mem.add`` 写路径后以
``selector.discriminate`` 常驻计数器测 ``notes>0`` 次数。臂3 应显著高于臂4；打平即
证明不了区分力。所有数字是本地代理指标（official_score 恒为 null）。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.coding.contrast_corpus import run_group
from benchmarks.coding.contrast_mining import ContrastGroup, Observation, mine
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

# 判定行字符长度差容限（oracle-gate 等长口径）。
LEN_TOLERANCE = 0.05

CAVEATS = (
    "整题净增（臂3 − 臂4，solver 侧整题净增 + 分仓库 bootstrap）需要模型评测重跑，本模块"
    "只覆盖判别侧区分力预检，不是 B3 四臂的完整结论",
    "证据对全部取自对照语料的真实回执判定行原文，只做配对选取，不改写、不合成",
    "等长口径沿用 oracle-gate：字符长度差 ≤5%",
    "official_score 恒为 null，全部数字为本地代理指标，不与任何公开榜单比较",
)


def equal_length(left: str, right: str) -> bool:
    """两行判定行字符长度差 ≤5% 视为等长对照。"""
    longest = max(len(left), len(right))
    return longest > 0 and abs(len(left) - len(right)) / longest <= LEN_TOLERANCE


def arm_pairs(members: list[Observation]) -> tuple[list[tuple[Observation, ...]], ...]:
    """从组成员构造臂3（相反对）与臂4（同状态对），各取等长配对。"""
    arm3: list[tuple[Observation, ...]] = []
    arm4: list[tuple[Observation, ...]] = []
    for index, left in enumerate(members):
        for right in members[index + 1 :]:
            if left.sha == right.sha or not equal_length(left.line, right.line):
                continue
            if left.state != right.state:
                arm3.append((left, right))
            else:
                arm4.append((left, right))
    return tuple(arm3), tuple(arm4)


def build(lab: Path, cache: Path) -> dict[str, Any]:
    """构造臂3/臂4 证据对并逐对测量判别产出。"""
    groups, _stats = mine(cache)
    totals = {"arm3": {"pairs": 0, "notes_gt_zero": 0, "notes_total": 0},
              "arm4": {"pairs": 0, "notes_gt_zero": 0, "notes_total": 0}}
    rows: list[dict[str, Any]] = []
    for group in groups:
        arm3, arm4 = arm_pairs(group.entries)
        for arm, pairs in (("arm3", arm3), ("arm4", arm4)):
            for pair in pairs:
                paired = ContrastGroup(group.repo, group.check, group.entry_index, list(pair))
                case = run_group(paired, lab, cache)
                notes = case["discriminator"]["notes_count"]
                totals[arm]["pairs"] += 1
                totals[arm]["notes_total"] += notes
                totals[arm]["notes_gt_zero"] += int(notes > 0)
                rows.append(
                    {
                        "arm": arm,
                        "repo": group.repo,
                        "check": group.check,
                        "shas": [m.sha for m in pair],
                        "states": [m.state for m in pair],
                        "notes_count": notes,
                    }
                )
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "B3 区分力消融的判别侧预检：臂3 能区分对 vs 臂4 同源等长不能区分对",
        "requirement": "第 2 项四臂消融的判别侧前提；solver 侧整题净增仍待模型重跑",
        "basis": (
            "判别器对相反对产出诊断笔记见 tests/test_diagnostic_selector.py；"
            "证据对全部来自对照语料真实回执判定行"
        ),
        "arms": totals,
        "arm3_minus_arm4_notes_gt_zero": (
            totals["arm3"]["notes_gt_zero"] - totals["arm4"]["notes_gt_zero"]
        ),
        "pairs": rows,
        "caveats": list(CAVEATS),
    }


def main() -> None:
    """按命令行构造臂3/臂4 证据对并写出判别侧预检结果。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    lab = args.lab.resolve()
    payload = build(lab, args.cache or (lab / "historical-tests"))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "contrast arms written",
        output=str(args.output),
        arm3=payload["arms"]["arm3"],
        arm4=payload["arms"]["arm4"],
    )


if __name__ == "__main__":
    main()
