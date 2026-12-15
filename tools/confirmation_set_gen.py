r"""未见确认集生成器: 按种子可复现地生成一批与旧确认集同族、不同实体的新题 (06 的题库格式).

用法 (在项目根执行):

    .venv\Scripts\python.exe tools\confirmation_set_gen.py --seed 20261215 --count 16 --out <目录>

生成 ``cases.jsonl``、``gold.jsonl`` 与 ``manifest.json``。评测时把前两个文件交给 06 的
评测入口, 不改动它的题库:

    .venv\Scripts\python.exe -m benchmarks.memory_api.cli --suite confirmation ^
        --cases <目录>\cases.jsonl --gold <目录>\gold.jsonl --arm full --out-dir <结果目录>

八个题型 (见 :mod:`tools.confirmation_set_families`) 与旧确认集一一对应, 中英文各半,
实体、星期、日期、编号都由种子决定。manifest 列出旧确认集的题号并标注为已见: 它们从
2026-12-14 起已被看过, 不再是未见集。

每次生成先做静态自检 (每侧的必需依据确实写在该侧来源里, 禁止出现的值确实来自新增的
那条来源), ``--check`` 再用 06 的加载器把文件读一遍。自检不跑系统、不看系统输出;
一旦某个种子的题目被逐条看过或用来调过参, 请换一个种子重新生成。
official_score: null · 本地代理指标。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from tools.confirmation_set_families import FAMILIES, generate  # noqa: E402

Dict = dict[str, Any]
FORBIDDEN = ("forbidden_current", "forbidden_scoped", "forbidden_foreign")
SEEN_SINCE = "2026-12-14"


def _sources(side: Dict) -> list[str]:
    """一侧写入的全部正文."""
    return [str(message["content"]) for add in side["adds"] for message in add["messages"]]


def audit(cases: list[Dict], golds: list[Dict]) -> list[str]:
    """静态自检生成器的真值, 返回问题清单 (空表示没有问题).

    必需依据必须能在该侧的来源里找到 (否则这道题无解); 禁止出现的值必须能在同一题某一侧
    的来源里找到 (否则这条禁令永远触发不了, 等于没写); 两侧的题号必须一致。只看题目与
    标准答案本身, 不跑系统。
    """
    problems: list[str] = []
    for case, gold in zip(cases, golds, strict=True):
        if case["case_id"] != gold["case_id"]:
            problems.append(f"题号不一致: {case['case_id']} / {gold['case_id']}")
        everywhere = [text for name in ("left", "right") for text in _sources(case[name])]
        for name in ("left", "right"):
            sources = _sources(case[name])
            for probe_id, probe in gold[name]["probes"].items():
                where = f"{case['case_id']} {name} {probe_id}"
                for group in probe["required"]:
                    if not any(token in text for token in group for text in sources):
                        problems.append(f"{where}: 必需依据不在来源里 {group}")
                for field in FORBIDDEN:
                    for token in probe.get(field, []):
                        if not any(token in text for text in everywhere):
                            problems.append(f"{where}: {field} 的值不在来源里 {token}")
    return problems


def seen_cases() -> list[Dict]:
    """旧确认集的题号: 已被看过, 视为已见."""
    path = ROOT / "benchmarks/memory_api/data/confirmation_cases.jsonl"
    if not path.exists():
        return []
    return [
        {"case_id": json.loads(line)["case_id"], "note": f"{SEEN_SINCE} 起已被看过, 视为已见"}
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def check(out: Path) -> int:
    """用 06 的加载器读一遍生成的文件, 返回题目数 (格式不对会直接报错)."""
    from benchmarks.memory_api.spec import load_cases, load_gold, match_gold

    cases, gold = load_cases(out / "cases.jsonl"), load_gold(out / "gold.jsonl")
    match_gold(cases, gold)
    return len(cases)


def write(out: Path, seed: int, count: int) -> list[Dict]:
    """生成 ``count`` 道题并写出三个文件, 返回题目列表."""
    cases, golds = generate(seed, count)
    problems = audit(cases, golds)
    if problems:
        raise ValueError("生成器自检未通过:\n" + "\n".join(problems))
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("cases.jsonl", cases), ("gold.jsonl", golds)):
        text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        (out / name).write_text(text, encoding="utf-8")
    languages = sorted({str(case["case_id"]).split("-")[-3] for case in cases})
    seen = seen_cases()
    manifest = {
        "seed": seed,
        "count": len(cases),
        "families": [family.__name__ for family in FAMILIES],
        "languages": languages,
        "seen": seen,
        "note": "题目被逐条看过或用来调参之后请换一个种子重新生成; official_score: null",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"生成 {len(cases)} 题 → {out}; 自检通过")
    print(f"旧确认集 {len(seen)} 题标注为已见 ({SEEN_SINCE} 起)")
    return cases


def main(argv: list[str] | None = None) -> None:
    """解析参数, 生成三个文件, 按 ``--check`` 用 06 的加载器核对格式."""
    parser = argparse.ArgumentParser(description="未见确认集生成器 (06 的题库格式)")
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--out", default="", help="输出目录 (缺省在临时目录下)")
    parser.add_argument("--check", action="store_true", help="用 06 的加载器核对格式")
    args = parser.parse_args(argv)
    default = Path(tempfile.gettempdir()) / "dmsa05" / f"holdout-{args.seed}"
    out = Path(args.out) if args.out else default
    write(out, args.seed, args.count)
    if args.check:
        print(f"06 的加载器核对通过: {check(out)} 题")
    print(
        "评测: python -m benchmarks.memory_api.cli --suite confirmation "
        f"--cases {out / 'cases.jsonl'} --gold {out / 'gold.jsonl'} "
        "--arm full --out-dir <结果目录>"
    )


if __name__ == "__main__":
    main()
