"""交付完成度审计（一次性核对脚本, 不属于评测框架本体）。"""

from __future__ import annotations

import json
from pathlib import Path

root = Path(".")
base = root / "benchmarks" / "results" / "memory-api-eval-1214"
data = root / "benchmarks" / "memory_api" / "data"
checks: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    """登记一项审计结论。"""
    checks.append((name, bool(ok), detail))


mods = sorted((root / "benchmarks" / "memory_api").glob("*.py"))
check("评测框架模块", len(mods) >= 30, f"{len(mods)} 个")
over = [p.name for p in mods if len(p.read_text(encoding="utf8").splitlines()) > 300]
check("全部模块 <=300 行", not over, str(over))

for name in (
    "cases.jsonl",
    "gold.jsonl",
    "confirmation_cases.jsonl",
    "confirmation_gold.jsonl",
    "confirmation_extra_cases.jsonl",
    "confirmation_extra_gold.jsonl",
    "judge_controls.json",
    "diagnostic.json",
):
    check(f"数据文件 {name}", (data / name).exists())

for name in (
    "report.md",
    "results.json",
    "records.json",
    "records.jsonl",
    "verdicts.jsonl",
    "conditions.jsonl",
    "summary.csv",
    "directions.csv",
    "arms.csv",
    "defects.md",
):
    check(f"产物 {name}", (base / name).exists())

rows = (base / "arms.csv").read_text(encoding="utf8").splitlines()[1:]
check("实验组总表含单方向对照", len(rows) == 13, str(len(rows)))
arms_dir = sorted(p.name for p in base.iterdir() if p.is_dir())
check("实验组与确认集目录", len(arms_dir) == 16, str(len(arms_dir)))
for single in ("only_01", "only_02", "only_03", "only_04", "only_05"):
    check(f"单方向对照 {single}", (base / f"arm-{single}" / "results.json").exists())

dev = json.loads((base / "results.json").read_text(encoding="utf8"))
src = dev["baseline_freeze"]["source"]
check("源码版本已冻结", bool(src.get("revision")), str(src.get("revision", ""))[:12])
check(
    "源码摘要已冻结",
    bool(src.get("source_digest", {}).get("digest")),
    str(src.get("source_digest", {}).get("digest", ""))[:16],
)
check("输入摘要已冻结", bool(dev["baseline_freeze"]["inputs"].get("cases_digest")))
check(
    "评分器版本已记录",
    dev["baseline_freeze"]["inputs"].get("scorer_version") == "memory-api-judge/1.0.0",
)
check("official_score 为 null", dev.get("official_score") is None)

metrics = dev["metrics"]
check("指标都带适用范围", all(m.get("scope") for m in metrics), f"{len(metrics)} 项")
check("指标都带异常处理", all(m.get("exceptions") for m in metrics))

check("可从记录重算", dev.get("recompute_from_records_identical") is True)
check("两次运行一致", dev.get("repeat_check", {}).get("summary") == "两次运行结果一致")

st = dev["judge_self_test"]
check("错误答案误放行 0", st["false_allow_numerator"] == 0)
check("错拒 0", st["false_reject_numerator"] == 0)

core = json.loads((base / "arm-core_01_05" / "results.json").read_text(encoding="utf8"))
cmp = core["comparison"]
check("核心组有改对", cmp["fixed"] > 0, f"改对 {cmp['fixed']} 改错 {cmp['broken']}")
check("核心组无退化", cmp["broken"] == 0)
check("实验组开关实测", core.get("features_observed", {}).get("support_state") == 1)
check("配对统计给出样本不足结论", "样本不足" in cmp["paired_stats"]["significance"])

conf = json.loads((base / "confirm-baseline" / "results.json").read_text(encoding="utf8"))
check("未见确认集已跑", conf["corpus"]["cases"] == 8, f"{conf['corpus']['cases']} 题")
check("确认集有独立答案文件", (data / "confirmation_gold.jsonl").exists())

registry = [
    json.loads(line)
    for line in (base / "conditions.jsonl").read_text(encoding="utf8").splitlines()
    if line.strip()
]
check("实验条件登记表条数与题数一致", len(registry) == dev["corpus"]["cases"], str(len(registry)))
check(
    "登记表带齐实验变量与对照条件",
    all(item.get("experimental_variable") and item.get("control_condition") for item in registry),
)
extra = json.loads((base / "extra-baseline" / "results.json").read_text(encoding="utf8"))
check("补充确认集已跑", extra["corpus"]["cases"] == 2, str(extra["corpus"]["cases"]))

doc = (root / "docs" / "algorithms" / "1214-eval.md").read_text(encoding="utf8")
check("算法文档存在", len(doc) > 3000)
check("含论文映射段落", "论文映射段落" in doc)
check("文档含联合复测结论", "联合复测结果" in doc)
check("文档含单方向复核结论", "单方向对照" in doc)

failed = [item for item in checks if not item[1]]
for name, ok, detail in checks:
    suffix = f"  [{detail}]" if detail else ""
    print(("PASS " if ok else "FAIL ") + name + suffix)
print()
print(f"总计 {len(checks)} 项, 通过 {len(checks) - len(failed)}, 失败 {len(failed)}")
