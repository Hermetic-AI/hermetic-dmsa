r"""05E 影子实验的模型供给器 (上层工具, 不属于 memory 层): 本机推理端 + 协议提示.

供给器只读 ``Task.source`` —— 临时编号与文字 —— 不读节点映射、撤销脚本与真值。回包
原样交给程序校验: 内容不是 JSON 时把原文当负载送回去, 由校验器按「必须是对象」拒绝;
传输失败算没有回包。每次调用的输入输出 token 与各段耗时记在 ``calls`` 里, 供实测报告
汇总。不安装权重、不训练、不访问付费接口。
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any
from urllib.request import Request, urlopen

from dmsa.memory.kernel.support_shadow import Reply, Task

SYSTEM = """You audit which statements support a conclusion in a personal memory store.
You get one conclusion (C), candidate premises (P1, P2, ...) and source rules (R1, R2, ...).
Nominate the dependency structure; a program checks it. Do not explain.

- conclusion_id is always "C".
- groups: each group lists the premise IDs that together are sufficient for the conclusion. \
Every premise inside a group is necessary; any one complete group supports the conclusion. \
Leave out premises that do not support the conclusion.
- A restatement of another premise is the same source, not a second independent basis: \
declare it in same_root_pairs as [restated_id, original_id], or leave it out of the groups.
- evidence_ids: the source rule IDs that justify the groups. Cite at least as many distinct \
source IDs as there are groups.
- Use only IDs from the input. A group has 1 to 4 premises; at most 8 groups.

Answer with JSON only, for example:
{"conclusion_id": "C", "groups": [["P1", "P2"]], "same_root_pairs": [], "evidence_ids": ["R1"]}"""
# 用户消息的模板: 输入 (临时编号与文字) 之后明确要求作答 —— 小模型会把裸露的 JSON 输入原样回显。
USER = "Input:\n{}\n\nPropose the dependency structure for C. Answer with one JSON object:"
# 提示版本: 系统提示或用户消息模板一变就换; 实测报告与影子记录都带着它。
PROMPT_VERSION = "shadow-prompt/1+" + hashlib.sha256((SYSTEM + USER).encode()).hexdigest()[:16]
OPTIONS = {"temperature": 0, "num_ctx": 4096}


def nano(answer: dict[str, Any], key: str) -> int:
    """读取推理端报告的纳秒数 (兼容带 ``_ns`` 后缀的旧字段名)."""
    return int(answer.get(key) or answer.get(f"{key}_ns") or 0)


class Ollama:
    """本机推理端的供给器: 只读 ``task.source``, 记下每次调用的 token 与耗时."""

    def __init__(self, base_url: str, model: str, seed: int, keep_alive: int) -> None:
        """记下推理端地址、模型名与采样参数; ``keep_alive`` 是调用之后模型驻留的秒数."""
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.seed = seed
        self.keep_alive = keep_alive
        self.calls: list[dict[str, Any]] = []
        self.replies: list[dict[str, Any]] = []  # 每次调用结束时的 (任务键, 负载)
        self.errors: list[str] = []
        self.started = 0
        self.unloaded = True  # 进程启动时模型尚未驻留: 第一次调用按冷启动计

    def fingerprint(self) -> dict[str, Any]:
        """模型指纹: 名称、清单摘要、参数规模、量化与推理端版本."""
        listed = [item for item in self._get("/api/tags")["models"] if item["model"] == self.model]
        entry = listed[0]
        return {
            "model": self.model,
            "digest": entry["digest"],
            "details": entry["details"],
            "server": self._get("/api/version")["version"],
            "think": False,
            "format": "json",
            "options": {**OPTIONS, "seed": self.seed},
        }

    def unload(self) -> None:
        """卸载模型, 让下一次调用是冷启动 (按这个意图分类, 不看推理端零点几秒的零碎加载)."""
        self._post({"model": self.model, "keep_alive": 0})
        self.unloaded = True

    def __call__(self, task: Task) -> Reply | None:
        """问一次: 只把 ``task.source`` (临时编号与文字) 拼成输入, 回包原样送回."""
        source = task.source
        payload = {
            "conclusion": {"id": source.conclusion.id, "text": source.conclusion.text},
            "premises": [{"id": item.id, "text": item.text} for item in source.premises],
            "sources": [{"id": item.id, "text": item.text} for item in source.sources],
        }
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {
                    "role": "user",
                    "content": USER.format(json.dumps(payload, ensure_ascii=False, indent=1)),
                },
            ],
            "stream": False,
            "format": "json",
            "think": False,
            "options": {**OPTIONS, "seed": self.seed},
            "keep_alive": self.keep_alive,
        }
        self.started += 1
        started = time.perf_counter()
        try:
            answer = self._post(body)
        except OSError as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
            return None
        wall = (time.perf_counter() - started) * 1000
        self.calls.append(
            {
                "task_id": task.key,
                "wall_ms": round(wall, 1),
                "cold": self.unloaded,
                "load_ms": round(nano(answer, "load_duration") / 1e6, 1),
                "prompt_ms": round(nano(answer, "prompt_eval_duration") / 1e6, 1),
                "eval_ms": round(nano(answer, "eval_duration") / 1e6, 1),
                "in_tokens": int(answer.get("prompt_eval_count") or 0),
                "out_tokens": int(answer.get("eval_count") or 0),
            }
        )
        self.unloaded = False
        content = answer.get("message", {}).get("content", "")
        try:
            loaded: object = json.loads(content) if isinstance(content, str) else content
        except ValueError:
            loaded = content  # 格式错: 原样交给校验器拒绝
        self.replies.append({"task_id": task.key, "payload": loaded})
        return Reply(loaded, task.revision, wall)

    def _get(self, path: str) -> dict[str, Any]:
        with urlopen(f"{self.base_url}{path}", timeout=30) as response:
            loaded: dict[str, Any] = json.load(response)
        return loaded

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        request = Request(  # 本机推理端, 固定地址
            f"{self.base_url}/api/chat",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=900) as response:
            loaded: dict[str, Any] = json.load(response)
        return loaded


__all__ = ["OPTIONS", "PROMPT_VERSION", "SYSTEM", "USER", "Ollama"]
