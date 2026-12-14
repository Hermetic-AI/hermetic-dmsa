"""问答评测的文本归一化、答案抽取、证据拼接与 Ollama 调用.

从 ``qa.py`` 拆出，保证单文件不超过 300 行；公共名字仍由 ``qa.py``
重新导出，既有调用方与测试不需要改导入路径。
"""

from __future__ import annotations

import re
import time
from typing import Any

import requests

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "dmsa-eval-qwen3:4b"
SYSTEM_PROMPT = (
    "You answer questions about the user using only the provided conversation excerpts. "
    "If the excerpts do not contain the answer, reply exactly: UNKNOWN. "
    "Reply with the shortest possible answer and no explanation."
)
STRICT_UNKNOWN_PROMPT = (
    "You answer questions about the user using ONLY the provided conversation excerpts. "
    "Before answering, check that the excerpts explicitly support the specific answer. "
    "If the answer is absent, incomplete, ambiguous, or only inferable from general "
    "knowledge, do not guess and do not mention missing context: reply exactly UNKNOWN. "
    "A topic match or a related preference is not sufficient evidence. "
    "If supported, reply with the shortest possible answer and no explanation."
)
ANSWER_ANYWAY_PROMPT = (
    "You answer questions about the user using only the provided conversation excerpts. "
    "Even if the excerpts seem incomplete, give your best short answer from them. "
    "Never reply UNKNOWN and never say the information is missing. "
    "Reply with the shortest possible answer and no explanation."
)
NO_MEMORY_PRIOR_PROMPT = (
    "Answer the question using your general world knowledge and any reasonable inference. "
    "There are no conversation excerpts. Give your best short answer; do not mention "
    "missing context and do not reply UNKNOWN. Reply with the shortest possible answer."
)
_WORD = re.compile(r"[^a-z0-9]+")


def normalize(text: object) -> str:
    """小写化并把非字母数字折叠成单空格."""
    return _WORD.sub(" ", str(text).lower()).strip()


def token_f1(prediction: str, gold: str) -> float:
    """SQuAD 风格 token F1."""
    pred_tokens = normalize(prediction).split()
    gold_tokens = normalize(gold).split()
    if not pred_tokens or not gold_tokens:
        return float(pred_tokens == gold_tokens)
    common = 0
    remaining = list(gold_tokens)
    for token in pred_tokens:
        if token in remaining:
            remaining.remove(token)
            common += 1
    if common == 0:
        return 0.0
    precision = common / len(pred_tokens)
    recall = common / len(gold_tokens)
    return 2 * precision * recall / (precision + recall)


def score_answer(prediction: str, golds: list[str]) -> dict[str, Any]:
    """对多个可接受答案取最好结果."""
    normalized_pred = normalize(prediction)
    substring = any(normalize(gold) and normalize(gold) in normalized_pred for gold in golds)
    f1 = max((token_f1(prediction, gold) for gold in golds), default=0.0)
    return {"substring": bool(substring), "f1": round(f1, 4)}


def extract_answer(raw: str) -> str:
    """从模型输出里取第一行有效答案，去掉前缀与续写痕迹."""
    for line in str(raw).splitlines():
        candidate = line.strip()
        if not candidate:
            continue
        for marker in ("Question:", "Now,", "Let me", "However,"):
            index = candidate.find(marker)
            if index > 0:
                candidate = candidate[:index].strip()
        for prefix in ("Answer:", "answer:", "A:"):
            if candidate.startswith(prefix):
                candidate = candidate[len(prefix) :].strip()
        if candidate:
            return candidate
    return str(raw).strip()


def hits_evidence(hits: Any, max_chars: int) -> str:
    """把检索命中拼成证据文本，单条按字符预算截断."""
    blocks: list[str] = []
    for index, hit in enumerate(hits, start=1):
        text = str(getattr(hit, "content", "")).strip()
        blocks.append(f"[evidence {index}]\n{text[:max_chars]}")
    return "\n\n".join(blocks)


def sessions_evidence(record: dict[str, Any], session_ids: list[str], max_chars: int) -> str:
    """把指定会话的原文拼成证据文本（recency 基线用）."""
    lookup = {
        str(sid): record["haystack_sessions"][index]
        for index, sid in enumerate(record["haystack_session_ids"])
    }
    blocks: list[str] = []
    for index, sid in enumerate(session_ids, start=1):
        turns = lookup.get(str(sid)) or []
        lines = [
            f"{turn.get('role', 'user')}: {str(turn.get('content', '')).strip()}"
            for turn in turns
            if isinstance(turn, dict)
        ]
        blocks.append(f"[evidence {index}] session={sid}\n" + "\n".join(lines)[:max_chars])
    return "\n\n".join(blocks)


def build_prompt(question: str, evidence: str, system: str | None = None) -> str:
    """组装用户提示；``system`` 非空时前置指令以兼容无 system 模板."""
    if not evidence:
        prompt = f"Question: {question}\nAnswer:"
    else:
        prompt = f"Excerpts:\n{evidence}\n\nQuestion: {question}\nAnswer:"
    return f"Instructions: {system}\n\n{prompt}" if system else prompt


def ask_ollama(
    base_url: str,
    model: str,
    prompt: str,
    *,
    system: str | None = SYSTEM_PROMPT,
    num_ctx: int = 4096,
    num_predict: int = 128,
    stop: list[str] | None = None,
    timeout: int = 600,
) -> dict[str, Any]:
    """调用本地 Ollama /api/chat；``system=None`` 时省略 system role."""
    messages: list[dict[str, str]] = [{"role": "user", "content": prompt}]
    if system is not None:
        messages.insert(0, {"role": "system", "content": system})
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": {
            "num_ctx": num_ctx,
            "num_predict": num_predict,
            "temperature": 0.0,
            **({"stop": stop} if stop else {}),
        },
    }
    started = time.time()
    response = requests.post(f"{base_url.rstrip('/')}/api/chat", json=payload, timeout=timeout)
    if response.status_code >= 400:
        payload.pop("think", None)
        response = requests.post(f"{base_url.rstrip('/')}/api/chat", json=payload, timeout=timeout)
    response.raise_for_status()
    body = response.json()
    answer = str((body.get("message") or {}).get("content") or "").strip()
    return {
        "answer": answer,
        "seconds": round(time.time() - started, 2),
        "prompt_tokens": body.get("prompt_eval_count"),
        "eval_tokens": body.get("eval_count"),
    }
