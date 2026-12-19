"""本地专用信息抽取器在相同开发题上的离线对照。"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import os
import struct
import time
from pathlib import Path
from typing import Any

LOG = logging.getLogger(__name__)

tree = ast.parse(Path(__file__).with_name("semantic_conditions.py").read_text(encoding="utf8"))
CASES = ast.literal_eval(
    next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "CASES" for t in node.targets)
    )
)


def target_coverage(rows: list[dict[str, Any]]) -> dict[str, int]:
    """按原文包含关系统计目标覆盖，仅用于条件候选召回。"""
    hit = total = extra = 0
    for row in rows:
        output = row["output"]
        if isinstance(output, list):
            output = output[0]
        elif "entities" in output:
            output = output["entities"]
        candidates = [
            item.get("text", "") if isinstance(item, dict) else item
            for values in output.values()
            for item in values
        ]
        targets = row["targets"]
        hit += sum(any(t in c and c in row["text"] for c in candidates) for t in targets)
        total += len(targets)
        extra += sum(1 for c in candidates if c and not any(t in c for t in targets))
    return {"hit": hit, "total": total, "unmatched_outputs": extra}


def main() -> None:
    """加载指定本地模型，记录每题输出、耗时与进程峰值。"""
    import psutil

    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["pp05", "pp15", "gliner"], required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--weights-only", action="store_true")
    args = parser.parse_args()
    process = psutil.Process(os.getpid())
    start = time.perf_counter()
    labels = ["时间", "地点", "适用对象"]
    if args.model.startswith("pp"):
        import paddle
        from paddlenlp import Taskflow

        paddle.set_device("cpu")
        name = "paddlenlp/PP-UIE-0.5B" if args.model == "pp05" else "paddlenlp/PP-UIE-1.5B"
        model = Taskflow(
            "information_extraction",
            schema=labels,
            schema_lang="zh",
            model=name,
            precision="float32",
            device_id=-1,
            tgt_length=24,
            batch_size=3,
        )
        inner = model.task_instance._model
        tied = bool(inner.config.tie_word_embeddings)
        shared = inner.lm_head.weight is inner.qwen2.embed_tokens.weight
        LOG.warning("WEIGHTS tied=%s shared=%s", tied, shared)
        if tied and not shared:
            raise RuntimeError("embedding and output weights are not tied")
        import numpy as np

        weight = Path.home() / ".paddlenlp/models" / name / "model-00001-of-00001.safetensors"
        with weight.open("rb") as checkpoint:
            header_length = struct.unpack("<Q", checkpoint.read(8))[0]
            header = json.loads(checkpoint.read(header_length))
            info = header["qwen2.embed_tokens.weight"]
            if info["dtype"] not in {"BF16", "U16"}:
                raise RuntimeError("unexpected checkpoint embedding dtype")
            width = info["shape"][1]
            checkpoint.seek(8 + header_length + info["data_offsets"][0])
            raw = np.frombuffer(checkpoint.read(8 * width * 2), dtype="<u2")
            expected = (raw.astype("uint32") << 16).view("float32").reshape(8, width)
        actual = inner.qwen2.embed_tokens.weight[:8].astype("float32").numpy()
        checkpoint_match = bool(np.array_equal(expected, actual))
        LOG.warning("CHECKPOINT embedding first eight rows match=%s", checkpoint_match)
        if not checkpoint_match:
            raise RuntimeError("loaded embedding differs from checkpoint")
        infer = model
    else:
        from gliner2 import AutoExtractor

        model = AutoExtractor.from_pretrained(".venv-gliner/model", map_location="cpu")

        def infer(text: str) -> object:
            """提取实体候选。"""
            return model.extract_entities(text, labels)

        tied, shared = None, None
        checkpoint_match = None
    load_seconds = time.perf_counter() - start
    loaded_rss = process.memory_info().rss
    if args.weights_only:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(
                {
                    "model": args.model,
                    "tied": tied,
                    "shared": shared,
                    "checkpoint_first_eight_rows_match": checkpoint_match,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf8",
        )
        return
    infer("仅周六开放。")
    rows = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for group, text, fact, terms, role in CASES:
        start = time.perf_counter()
        result = infer(text)
        row = {
            "group": group,
            "text": text,
            "expected_fact": fact,
            "targets": terms.split("|"),
            "expected_role": role,
            "output": result,
            "seconds": time.perf_counter() - start,
            "rss": process.memory_info().rss,
        }
        rows.append(row)
        args.out.with_suffix(".partial.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2, default=str), encoding="utf8"
        )
        LOG.warning("%s %s/%s", args.model, len(rows), len(CASES))
    report = {
        "model": args.model,
        "device": "cpu",
        "load_seconds": load_seconds,
        "loaded_rss": loaded_rss,
        "peak_working_set": getattr(process.memory_info(), "peak_wset", None),
        "tied": tied,
        "shared": shared,
        "checkpoint_first_eight_rows_match": checkpoint_match,
        "rows": rows,
        "target_coverage": target_coverage(rows),
    }
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf8"
    )


if __name__ == "__main__":
    main()
