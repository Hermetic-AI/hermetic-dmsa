"""把整段会话压缩成确定性的工程经验卡: 症状、根因、最终修复与验证."""

from __future__ import annotations

import re
from dataclasses import dataclass

from dmsa.memory.adapters.code import TEST, Span, matches_test
from dmsa.memory.adapters.verification import Verdict, verdicts
from dmsa.memory.coding.extraction import DEFINITION_RE, PATH_RE, SYMBOL_RE, line_verdict
from dmsa.memory.coding.models import SourceMessage

EPISODE_PREFIX = "[episode]"
SUPERSEDED_OUTCOME = "superseded"
# 全部尝试失败时保留的失败尝试卡结局: 永不进入已验证修法列表 (方案 §4.1),
# 仅用于提醒复核, 不因缺少成功修复而丢失排错经验.
FAILED_ATTEMPT_OUTCOME = "failed_attempt"
MAX_CARD_CHARS = 1800
_FAILURE_RE = re.compile(r"Traceback|AssertionError|\bFAILED\b|未通过|测试失败|失败|报错", re.I)
_ROOT_CAUSE_RE = re.compile(r"(?:根因|原因|因为|导致|问题在于|due to|root cause|because)", re.I)


@dataclass(frozen=True)
class EpisodeCard:
    """会话级经验卡及其可检索文本."""

    symptom: str
    root_cause: str
    failed_attempts: int
    patch_path: str
    patch_body: str
    validation: str
    outcome: str
    paths: tuple[str, ...]
    symbols: tuple[str, ...]
    text: str
    spans: tuple[Span, ...]


def _first_line(text: str, limit: int = 160) -> str:
    """取第一条非空行并截断."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:limit]
    return ""


def build_episodes(messages: tuple[SourceMessage, ...]) -> tuple[EpisodeCard, ...]:
    """按来源顺序返回所有有验证依据的补丁，各文件独立配对。"""
    latest = {v.patch.span: v for v in verdicts(messages)}
    return tuple(from_verdict(messages, v) for v in latest.values() if v.passed)


def build_episode(messages: tuple[SourceMessage, ...]) -> EpisodeCard | None:
    """兼容单卡调用方，返回最近验证的修复。"""
    cards = build_episodes(messages)
    return max(
        cards,
        key=lambda c: next((s.index, s.start) for s in c.spans if s.field == "validation"),
        default=None,
    )


def from_verdict(messages: tuple[SourceMessage, ...], event: Verdict) -> EpisodeCard:
    """从明确匹配的补丁和验证构造来源字段。"""
    patch, verification, test_span, start = event.patch, event.line, event.span, event.turn
    symptom = _first_line(messages[start].content) if messages[start].role == "user" else ""
    pos = messages[start].content.find(symptom)
    spans = [patch.span, test_span]
    if symptom:
        spans.append(Span("symptom", start, pos, pos + len(symptom)))
    root_cause = ""
    failed = 0
    for i in range(start, patch.span.index + 1):
        offset = 0
        msg = messages[i]
        for line in msg.content.splitlines(keepends=True):
            if i == patch.span.index and offset >= patch.span.start:
                break
            if (
                msg.role == "tool"
                and line_verdict(line) is not None
                and any(matches_test(t, patch.path) for t in TEST.findall(line))
            ):
                spans.append(Span("before_test", i, offset, offset + len(line)))
            relevant = not TEST.search(line) or any(
                matches_test(t, patch.path) for t in TEST.findall(line)
            )
            if relevant and _FAILURE_RE.search(line):
                failed += 1
                spans.append(Span("failure", i, offset, offset + len(line)))
            if (
                relevant
                and _ROOT_CAUSE_RE.search(line)
                and msg.role != "user"
                and not re.search(r"maybe|possibly|perhaps|可能|猜测", line, re.I)
            ):
                root_cause = line.strip()[:200]
                spans = [span for span in spans if span.field != "cause"]
                spans.append(Span("cause", i, offset, offset + len(line)))
            offset += len(line)
    patch_path, patch_body = patch.path, patch.body
    outcome = "reported_success"
    paths = tuple(
        dict.fromkeys(
            (patch_path, *PATH_RE.findall(f"{root_cause}\n{symptom}"))
            if patch_path
            else PATH_RE.findall(f"{root_cause}\n{symptom}")
        )
    )
    symbols = tuple(
        dict.fromkeys((*SYMBOL_RE.findall(patch_body), *DEFINITION_RE.findall(patch_body)))
    )
    lines = [
        f"{EPISODE_PREFIX} 症状: {symptom}" if symptom else f"{EPISODE_PREFIX}",
        f"根因: {root_cause}" if root_cause else "",
        f"失败尝试: {failed} 次" if failed else "",
        f"修复文件: {patch_path}" if patch_path else "",
        f"验证: {verification}",
    ]
    body_lines = [line for line in lines if line]
    if patch_path and patch_body:
        body_lines.append(f"```{patch.language} path={patch_path}\n{patch_body}\n```")
    text = "\n".join(body_lines)
    if len(text) > MAX_CARD_CHARS:
        text = text[:MAX_CARD_CHARS] + "\n[truncated]"
    return EpisodeCard(
        symptom=symptom,
        root_cause=root_cause,
        failed_attempts=failed,
        patch_path=patch_path,
        patch_body=patch_body,
        validation=verification,
        outcome=outcome,
        paths=paths,
        symbols=symbols,
        text=text,
        spans=tuple(spans),
    )
