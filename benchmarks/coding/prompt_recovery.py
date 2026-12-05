"""从回答缓存恢复 prompt 正文，并解析其中的源码段、补读段与证据段。

回答缓存 `.experiments/.../fresh-cache/<prompt_hash>.json` 每条都带 `context`（完整 token
序列）与 `prompt_eval_count`。`decode(context[:prompt_eval_count])` 就是当次 prompt 正文，
`decode(context[prompt_eval_count:])` 与同一条的 `response` 逐条一致，因此边界是实测确认的。

本模块只做恢复与解析，不做任何判定，也不调用模型推理：tokenizer 来自本地 Ollama 的
`/api/show`（只取词表与 merges）。
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any

URL = "http://127.0.0.1:11434/api/show"
BUDGET = 256
MARKER = "Prior memory (quoted observations):"
SOURCE_MARK = "Source files:\n"
SUPPLEMENT_MARK = "Additional current source (numbered):\n"
END_MARK = "\n/no_think"
PATH_TAG = re.compile(r"\[path=([^\]]+)\]")
ANCHOR = re.compile(r"^\[anchors\] (.+)$", re.M)
FIXED_FILE = re.compile(r"修复文件: (\S+)")
DIFF_OPEN = re.compile(r"^```diff path=(\S+)")
ENTRY = re.compile(r"^entry=(\S+?)::", re.M)
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+")
NUMBERED = re.compile(r"^(\d+)\|", re.M)
PADDING = re.compile(r"(?: \.)+")
NODEID = re.compile(r"[\w./-]+\.py::[\w.\[\]-]+")
SPLIT_PATTERN = (
    r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}|"
    r" ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
)


def codec(model: str) -> Any:
    """用本地 Ollama 的词表与 merges 重建与生成时一致的 tokenizer（不做推理）。"""
    from tokenizers import Regex, Tokenizer, decoders, models, pre_tokenizers

    body = json.dumps({"model": model, "verbose": True}).encode()
    request = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        meta = json.load(response)["model_info"]
    vocab = {token: index for index, token in enumerate(meta["tokenizer.ggml.tokens"])}
    merges = [tuple(item.split(" ", 1)) for item in meta["tokenizer.ggml.merges"]]
    tokenizer = Tokenizer(models.BPE(vocab, merges))
    tokenizer.pre_tokenizer = pre_tokenizers.Sequence(
        [
            pre_tokenizers.Split(Regex(SPLIT_PATTERN), behavior="isolated"),
            pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False),
        ]
    )
    tokenizer.decoder = decoders.ByteLevel()
    return tokenizer


def split_prompt(prompt: str) -> dict[str, str]:
    """把恢复出的 prompt 切成源码段、补读段与证据段。"""
    marker = prompt.find(MARKER)
    head = prompt[:marker] if marker >= 0 else prompt
    evidence = prompt[marker + len(MARKER) :] if marker >= 0 else ""
    end = evidence.find(END_MARK)
    if end >= 0:
        evidence = evidence[:end]
    source = ""
    start = head.find(SOURCE_MARK)
    if start >= 0:
        source = head[start + len(SOURCE_MARK) :]
        cut = source.find(SUPPLEMENT_MARK)
        if cut >= 0:
            source = source[:cut]
    supplement = ""
    spot = head.find(SUPPLEMENT_MARK)
    if spot >= 0:
        supplement = head[spot + len(SUPPLEMENT_MARK) :]
    return {"source": source, "supplement": supplement, "evidence": evidence}


def shown_lines(source: str) -> dict[str, set[int]]:
    """解析 prompt 的源码段，返回每个文件实际展示的行号集合。"""
    try:
        mapping = json.loads(source)
    except ValueError:
        return {}
    if not isinstance(mapping, dict):
        return {}
    return {
        str(path): {int(number) for number in NUMBERED.findall(str(text))}
        for path, text in mapping.items()
    }


def runs(numbers: set[int]) -> list[list[int]]:
    """把行号集合压成连续区间，便于落盘。"""
    out: list[list[int]] = []
    for value in sorted(numbers):
        if out and value == out[-1][1] + 1:
            out[-1][1] = value
        else:
            out.append([value, value])
    return out


def clean_path(token: str) -> str:
    """去掉 diff 的 a/ b/ 前缀与 nodeid 后缀，只留文件路径。"""
    path = token.split("::")[0].strip()
    for prefix in ("a/", "b/"):
        if path.startswith(prefix):
            path = path[len(prefix) :]
    return path


def parse_hunks(evidence: str) -> list[dict[str, Any]]:
    """按 diff 上下文解析 hunk，路径取最近的 diff 头或 ---/+++ 行。"""
    hunks: list[dict[str, Any]] = []
    current = ""
    for line in evidence.splitlines():
        stripped = line.strip()
        opened = DIFF_OPEN.match(stripped)
        if opened:
            current = clean_path(opened.group(1))
        elif stripped.startswith(("--- ", "+++ ")):
            candidate = clean_path(stripped[4:].split("\t")[0])
            if candidate.endswith(".py"):
                current = candidate
        else:
            found = HUNK.match(stripped)
            if found:
                hunks.append(
                    {
                        "path": current,
                        "old_start": int(found.group(1)),
                        "old_count": int(found.group(2) or 1),
                    }
                )
    return hunks


def evidence_paths(evidence: str) -> list[str]:
    """汇总证据里出现的文件路径（标签、修复文件、entry、anchors、diff 头）。"""
    raw: list[str] = []
    for pattern in (PATH_TAG, FIXED_FILE, ENTRY):
        raw.extend(found.group(1) for found in pattern.finditer(evidence))
    raw.extend(line.strip() for line in ANCHOR.findall(evidence))
    raw.extend(hunk["path"] for hunk in parse_hunks(evidence))
    out = set()
    for item in raw:
        for token in item.split():
            path = clean_path(token)
            if path.endswith(".py"):
                out.add(path)
    return sorted(out)


def evidence_body(evidence: str) -> str:
    """去掉 `window()` 的 ` .` 占位与首尾空白后的证据正文。"""
    return PADDING.sub("", evidence).strip()


def hunk_span(hunk: dict[str, Any]) -> set[int]:
    """Hunk 在旧文件里覆盖的行号集合。"""
    return set(range(hunk["old_start"], hunk["old_start"] + hunk["old_count"]))


def parse_edits(response: str) -> tuple[bool, list[dict[str, Any]]]:
    """解析回答里的 edits 列表；不可解析时如实返回 False。"""
    try:
        payload = json.loads(response)
    except ValueError:
        return False, []
    edits = payload.get("edits") if isinstance(payload, dict) else None
    if not isinstance(edits, list):
        return False, []
    return True, [item for item in edits if isinstance(item, dict)]
