"""跨模型条件抽取试验，逐题保存原始输出与资源。"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.scope_complex_cases import CASES

LOG = logging.getLogger(__name__)


def main() -> None:
    """四个离线方案各运行同一批句子，失败保留，不静默跳过。"""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model", choices=["pp05", "pp15", "gliner", "gliner_multi", "qwen8"], required=True
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dataset", choices=["complex", "long"], default="complex")
    args = parser.parse_args()
    cases = CASES
    if args.dataset == "long":
        from benchmarks.scope_long_cases import CASES as long_cases

        cases = long_cases
    start = time.perf_counter()
    process = None
    if args.model in {"pp05", "pp15"}:
        os.environ["OMP_NUM_THREADS"] = "4"
        os.environ["MKL_NUM_THREADS"] = "4"
        import paddle
        import psutil
        from paddlenlp import Taskflow

        process = psutil.Process(os.getpid())
        paddle.set_device("cpu")
        name = "0.5B" if args.model == "pp05" else "1.5B"
        model = Taskflow(
            "information_extraction",
            schema=["适用条件"],
            schema_lang="zh",
            batch_size=1,
            model="paddlenlp/PP-UIE-" + name,
            precision="float32",
            device_id=-1,
            tgt_length=40,
        )
        inner = model.task_instance._model
        if (
            inner.config.tie_word_embeddings
            and inner.lm_head.weight is not inner.qwen2.embed_tokens.weight
        ):
            raise RuntimeError("共享权重不一致")

        def infer(text: str) -> dict[str, Any]:
            """抽取原文条件候选。"""
            model.set_schema(["适用条件"])
            raw = model(text)
            timer = time.perf_counter()
            model.set_schema({"事实": ["适用条件", "排除条件", "待确认条件"]})
            relations = model(text)
            return {
                "raw": raw,
                "relations": relations,
                "relation_seconds": time.perf_counter() - timer,
            }

    elif args.model in {"gliner", "gliner_multi"}:
        import psutil
        import torch
        from gliner2 import AutoExtractor

        process = psutil.Process(os.getpid())
        torch.set_num_threads(4)
        model = AutoExtractor.from_pretrained(".venv-gliner/model", map_location="cpu")
        labels = (
            {
                "时间范围": "规则生效的日期或时间范围",
                "适用地区": "限定规则适用的地区",
                "适用对象": "限定规则适用的人员或群体",
                "适用环境": "限定规则成立的设备、软件版本或运行环境",
                "例外条件": "不适用或排除的范围",
                "待确认状态": "未批准、未验证、条件尚不明确",
            }
            if args.model == "gliner_multi"
            else ["适用条件"]
        )

        def infer(text: str) -> dict[str, Any]:
            """抽取原文条件候选。"""
            raw = model.extract_entities(text, labels)
            timer = time.perf_counter()
            relations = model.extract_relations(
                text, ["适用条件", "排除条件", "待确认条件"], include_spans=True
            )
            return {
                "raw": raw,
                "relations": relations,
                "relation_seconds": time.perf_counter() - timer,
            }

    else:
        from benchmarks.semantic_conditions import chat
        from dmsa.memory.adapters.semantic_conditions import extract

        def infer(text: str) -> dict[str, Any]:
            """提取条件及其事实归属。"""
            return asdict(extract(text, lambda task, doc: chat("qwen3:8b", task, doc)))

    load_seconds = time.perf_counter() - start
    start = time.perf_counter()
    infer("只在周日开放。")
    warm_seconds = time.perf_counter() - start
    rows = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for index, (group, text, targets) in enumerate(cases):
        start = time.perf_counter()
        try:
            result = infer(text)
            error = None
        except Exception as exc:
            result = {}
            error = f"{type(exc).__name__}: {exc}"
        rows.append(
            {
                "id": index + 1,
                "group": group,
                "text": text,
                "gold": targets,
                "result": result,
                "error": error,
                "seconds": time.perf_counter() - start,
            }
        )
        report = {
            "model": args.model,
            "load_seconds": load_seconds,
            "warm_seconds": warm_seconds,
            "peak_working_set": getattr(process.memory_info(), "peak_wset", None)
            if process
            else None,
            "rows": rows,
        }
        args.out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf8"
        )
        LOG.warning("%s %d/%d error=%s", args.model, index + 1, len(cases), error)


if __name__ == "__main__":
    main()
