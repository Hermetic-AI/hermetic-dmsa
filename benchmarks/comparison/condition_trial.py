"""原文级条件标注对照。人工组只输入原件属性，不输入题目目标。"""

import json
import sys
from typing import Any

from benchmarks.comparison.embedding import LocalEmbedding
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, retrieval_trial
from dmsa.memory.coding.time_order import Condition, condition, manual_conditions

_FIXTURES = (
    (
        "drink",
        "morning",
        "早餐喝",
        ("我原来早餐喝牛奶。", "我早餐换成喝豆浆。", "我这次早餐喝粥。", "同事早餐喝咖啡。"),
    ),
    (
        "seat",
        "flight",
        "飞机座位选",
        (
            "我当初飞机座位选靠窗。",
            "我的飞机座位改选过道。",
            "我本次飞机座位选中间。",
            "朋友的飞机座位选后排。",
        ),
    ),
    (
        "drink",
        "evening",
        "晚餐喝",
        (
            "我早先晚餐喝乌龙茶。",
            "我的晚餐饮品已调整为白水。",
            "临时决定晚餐喝橙汁。",
            "姐姐晚餐喝可乐。",
        ),
    ),
    (
        "seat",
        "train",
        "高铁座位选",
        (
            "我此前高铁座位选过道。",
            "从现在开始高铁座位选靠窗。",
            "仅此一趟高铁座位选中间。",
            "妈妈高铁座位选前排。",
        ),
    ),
)


def replay() -> dict[str, Any]:
    """同一写入对比基线、人工条件和自动条件。"""
    model = LocalEmbedding("qwen3-onnx", 30)
    rows = []
    errors = {"owner": 0, "fields": 0, "scene": 0, "period": 0}
    for j, (field, scene, attr, docs) in enumerate(_FIXTURES):
        mem = CodingMemory(
            ":memory:",
            policy=SearchPolicy(
                scope_revision=1, support_state=1, cjk_bigrams=True, max_tokens=1200
            ),
            embedder=model,
        )
        try:
            for i, doc in enumerate(docs):
                mem.add(str(i), "u", str(i), [SourceMessage("user", doc)])
            ids = {
                row[0]: docs.index(row[1])
                for row in mem.store.db.execute("SELECT id,text FROM chunks")
            }
            labels = {}
            for cid, k in ids.items():
                label = Condition(
                    k != 3, (field,), (scene,), ("past", "current", "once", "unknown")[k]
                )
                labels[("u", cid)] = label
                auto = condition(docs[k])
                for key in errors:
                    errors[key] += int(getattr(auto, key) != getattr(label, key))
            for arm in ("control", "manual", "auto"):
                token = manual_conditions.set(labels if arm == "manual" else None)
                try:
                    with retrieval_trial(temporal=arm != "control"):
                        for target, when in enumerate(("以前", "现在", "这次")):
                            hits = mem.search(f"我{when}{attr}什么？", "u", 5)
                            order = [ids[h.id] for h in hits]
                            rows.append(
                                {
                                    "user": j,
                                    "arm": arm,
                                    "target": target,
                                    "order": order,
                                    "first": target in order[:1],
                                }
                            )
                finally:
                    manual_conditions.reset(token)
        finally:
            mem.close()
    return {"official_score": None, "errors": errors, "rows": rows}


if __name__ == "__main__":
    sys.stdout.write(json.dumps(replay()) + "\n")
