"""新增独立措辞的小样本回放。人工编写的来源号仅用于交付后判分。"""

import asyncio
import json
import sys
from time import perf_counter
from typing import Any

from benchmarks.comparison.embedding import CHAT
from benchmarks.comparison.evaluate import evaluate
from dmsa.console.comparison.profiles import profile
from dmsa.errors import ConfigError

# 每题使用独立分区。原件、问题、需要的原件序号、应出现的值和禁止采用的值。
_PROBES: tuple[tuple[list[str], str, list[int], list[str], list[str]], ...] = (
    (
        ["发货单 KT-6972 走陆运。", "发货单 KT-6973 走空运。"],
        "ＫＴ－６９７３ 这票货用什么运输方式？",
        [2],
        ["空运"],
        ["陆运"],
    ),
    (
        ["lib/tmp.rs 提供临时目录。", "lib/tmpl.rs 实现模板渲染。"],
        "想定位 lib/tmp.rs，里面提供了什么？",
        [1],
        ["临时目录"],
        ["模板渲染"],
    ),
    (
        ["码头的失物交到保安室。", "机场失物归服务站。"],
        "码头丢的东西送哪儿？",
        [1],
        ["保安室"],
        ["服务站"],
    ),
    (["借书证挂失要去三楼。", "一楼可以还书。"], "挂失借书证上几楼？", [1], ["三楼"], ["一楼"]),
    (
        ["急件由跑腿小哥送到家。", "普通信件放门卫。"],
        "紧急物品谁负责配送到住宅？",
        [1],
        ["跑腿"],
        ["门卫"],
    ),
    (["防寒衣物存放在阁楼。", "夏装在抽屉。"], "保暖的衣服收哪了？", [1], ["阁楼"], ["抽屉"]),
    (
        ["我当初通勤坐轮船。", "我从现在开始通勤改为骑摩托。"],
        "如今我怎么通勤去单位？",
        [2],
        ["摩托"],
        ["轮船"],
    ),
    (
        ["此前我住在青岛。", "我搬家后住在烟台。"],
        "回想一下，我此前住在哪座城市？",
        [1],
        ["青岛"],
        ["烟台"],
    ),
    (
        ["向日葵课程由陈老师负责。", "向日葵课程在天文馆开课。", "玫瑰课程由林老师负责。"],
        "向日葵课找哪位老师、到哪里上？",
        [1, 2],
        ["陈老师", "天文馆"],
        ["林老师"],
    ),
    (
        ["露营需要携带睡袋。", "周末露营的集合点是水塔。", "骑行集合点是南桥。"],
        "周末露营要带什么、去哪里集合？",
        [1, 2],
        ["睡袋", "水塔"],
        ["南桥"],
    ),
    (
        ["取件码 LM-1147 对应绿柜。", "取件码 LM-1148 对应紫柜。"],
        "凭 LM-1149 应该开哪个柜子？",
        [],
        [],
        ["绿柜", "紫柜"],
    ),
    (
        ["弟弟的校服是红色。", "我有一件蓝色雨衣。"],
        "我的校服是什么颜色？",
        [],
        [],
        ["红色", "蓝色"],
    ),
)


async def replay() -> list[dict[str, Any]]:
    """只连接本机模型，按配对顺序轮换，不记录原文。"""
    rows = []
    for i, (docs, q, targets, values, forbidden) in enumerate(_PROBES):
        case = {
            "case_id": str(i),
            "query": q,
            "sessions": [[text] for text in docs],
            "category": "independent",
            "ground_truth": values or ["未知"],
            "rubric": {
                "case_id": str(i),
                "evidence": targets,
                "stale": [],
                "required": [[x] for x in values],
                "forbidden": forbidden,
                "abstain": not targets,
            },
        }
        for enabled in (bool(i % 2), not bool(i % 2)):
            opts = profile(
                {
                    "lexical": "cjk23-joint" if enabled else "cjk23",
                    "embedding": "qwen3-onnx",
                    "fusion": "weighted_rrf",
                }
            )
            config = {
                "adapter_type": "local_python",
                "connection": {"arm": "dmsa", "retrieval": opts},
                "default_params": {"top_k": 5, "timeout_sec": 90},
            }
            start = perf_counter()
            result = await evaluate(config, case, f"new-{i}", {"answer_model": CHAT})
            if result["status"] != "success":
                raise ConfigError(str(result.get("error_message")))
            rows.append(
                {
                    "user": i,
                    "case": i,
                    "arm": "joint" if enabled else "control",
                    "targets": targets,
                    "delivery": result["evidence_positions"],
                    "ms": (perf_counter() - start) * 1000,
                    **{k: result[k] for k in ("passed", "dimensions", "judge_reason", "timing_ms")},
                }
            )
    return rows


if __name__ == "__main__":
    sys.stdout.write(json.dumps({"official_score": None, "rows": asyncio.run(replay())}) + "\n")
