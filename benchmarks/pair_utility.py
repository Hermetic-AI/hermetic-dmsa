"""离线读取四臂 JSONL 或用项目发布清单做可复现的本地行动示例。"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from dmsa.gradient.pair_utility import Trial, evaluate_holdout, learn, run_trial
from dmsa.gradient.policy import OfflineRSIError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, estimate_tokens


def demo() -> list[Trial]:
    """用实际写入及状态视图的两份来源，逐一遮挡后计算清单是否完整。"""
    with (
        TemporaryDirectory() as tmp,
        closing(CodingMemory(Path(tmp) / "demo.sqlite", policy=SearchPolicy())) as memory,
    ):
        for i, line in enumerate(
            (
                "星帆项目的发布安排：每周五发布，必须先通过回归测试。",
                "星帆项目的发布日改成周三，其他要求不变。",
                "云帆项目每周一发布。",
            )
        ):
            memory.add(str(i), "demo", str(i), [SourceMessage("user", line)])
        result = memory.views.task_state(
            "星帆项目的上线清单", "demo", "", 5, memory.policy, None, None
        )
        items = {row["id"]: row for row in result["data"]}
        if len(items) != 2:
            raise OfflineRSIError("demo requires two sources")
        a, b = sorted(items)

        def judge(ids: tuple[str, ...], budget: int) -> bool:
            if estimate_tokens("\n".join(items[i]["content"] for i in ids)) > budget:
                raise OfflineRSIError("demo budget exceeded")
            fields = {items[i]["field"]: items[i]["value"] for i in ids}
            return fields == {"日期": "周三", "要求": "通过回归测试"}

        return [run_trial("release", "checklist-v1", a, b, 128, judge)]


def report(trials: list[Trial]) -> dict[str, Any]:
    """输出可审查的建议，不自动改策略或给来源加分。"""
    if not trials:
        raise OfflineRSIError("empty trial set")
    return {
        "official_score": None,
        "trials": [asdict(t) for t in trials],
        "pairs": [
            {
                "reader": r,
                "a": a,
                "b": b,
                "budget": k,
                **asdict(e),
                "recommendation": e.recommendation,
            }
            for (r, a, b, k), e in learn(trials).items()
        ],
    }


def _read(path: Path) -> list[Trial]:
    return [
        Trial(**json.loads(line))
        for line in path.read_text("utf-8-sig").splitlines()
        if line.strip()
    ]


def main() -> None:
    """未指定输入时运行合成示例。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?")
    parser.add_argument("--holdout", type=Path)
    args = parser.parse_args()
    try:
        trials = demo() if args.input is None else _read(args.input)
        result = report(trials)
        if args.holdout:
            if args.input is None:
                parser.error("supply a training file before --holdout")
            result["holdout"] = evaluate_holdout(trials, _read(args.holdout))
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError, TypeError, OfflineRSIError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
