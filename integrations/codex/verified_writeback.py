"""Codex Stop：仅把经登记检查验证的短经验交给 CodingMemory。"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

LOG = logging.getLogger(__name__)
_SECRET = re.compile(
    r"(?i)\b(?:sk[-_][\w-]{8,}|gh[pousr]_[\w]{8,}|github_pat_[\w]{8,}|"
    r"AKIA[A-Z0-9]{16}|Bearer\s+\S+)|https?://|"
    r"(?:api[_ -]?key|password|secret|access[_ -]?token)\s*[:=]|-----BEGIN"
)
_FIELDS = ("symptom", "condition", "lesson")


class WritebackError(Exception):
    """候选、证据或 MCP 回执不符合写回契约。"""


def digest(value: bytes) -> str:
    """为工作快照和请求产生稳定指纹。"""
    return hashlib.sha256(value).hexdigest()


def git(root: Path, *args: str) -> bytes:
    """以受限时长读取仓库状态。"""
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=True, timeout=12
    ).stdout


def snapshot(root: Path) -> tuple[str, set[str]]:
    """指纹包括 HEAD、暂存与工作树变动、未跟踪文件的当前字节。"""
    top = Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip())).resolve()
    if top != root:
        raise WritebackError("workspace_not_repo_root")
    head = git(root, "rev-parse", "HEAD")
    names = ("diff", "--no-renames", "--name-only", "-z")
    changed = git(root, *names, "HEAD", "--") + git(root, *names, "--cached", "HEAD", "--")
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z")
    files = {os.fsdecode(name) for name in (changed + untracked).split(b"\0") if name}
    manifest: list[str | list[str | None]] = [
        head.decode().strip(),
        digest(git(root, "diff", "--cached", "--binary", "HEAD")),
    ]
    for name in sorted(files):
        path = root / name
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise WritebackError("unsupported_changed_path")
        if path.exists() and (not path.is_file() or path.stat().st_size > 8_000_000):
            raise WritebackError("unsupported_changed_file")
        manifest.append([name, digest(path.read_bytes()) if path.exists() else None])
    return digest(json.dumps(manifest, ensure_ascii=True).encode()), files


def state_path(state: Path, root: Path, session: str) -> Path:
    """同一仓库同一会话共享候选记录。"""
    return state / (digest(json.dumps([str(root), session]).encode()) + ".json")


def write_state(path: Path, data: dict[str, Any]) -> None:
    """以原子替换保存状态，重试时只读取完整记录。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        json.dump(data, temporary, ensure_ascii=True)
    target = Path(temporary.name)
    try:
        target.replace(path)
    finally:
        target.unlink(missing_ok=True)


def read_proof(state: Path, root: Path, session: str) -> dict[str, Any] | None:
    """读取对应会话候选。"""
    path = state_path(state, root, session)
    if not path.is_file():
        return None
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _summary(candidate: dict[str, Any]) -> str:
    """仅提取约定的短字段，排除命令输出与原始会话。"""
    values = [candidate.get(field) for field in _FIELDS]
    if any(
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 240
        or len(value.splitlines()) != 1
        or _SECRET.search(value)
        for value in values
    ):
        raise WritebackError("invalid_or_sensitive_summary")
    return "\n".join(f"{key}: {value}" for key, value in zip(_FIELDS, values, strict=True))


def stage(
    root: Path, session: str, state: Path, enrollment: dict[str, Any], candidate: dict[str, Any]
) -> str:
    """先登记候选，再运行本仓库预先配置的检查。"""
    if not session or Path(enrollment["workspace"]).resolve() != root:
        raise WritebackError("workspace_not_enrolled")
    path = state_path(state, root, session)
    write_state(path, {"workspace": str(root), "state": "candidate"})
    label = candidate.get("check")
    rule = enrollment["checks"].get(label, {})
    paths = set(rule.get("paths", []))
    argv = rule.get("argv")
    repo = enrollment.get("repo")
    if (
        not isinstance(repo, str)
        or not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", repo)
        or not isinstance(label, str)
        or not re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", label)
        or not paths
        or not isinstance(argv, list)
        or not argv
        or not all(isinstance(arg, str) and arg for arg in argv)
    ):
        raise WritebackError("check_not_enrolled")
    summary = _summary(candidate)
    fingerprint, changed = snapshot(root)
    proof = {
        "workspace": str(root),
        "snapshot": fingerprint,
        "repo": repo,
        "state": "candidate",
    }
    write_state(path, proof)
    if not changed or not changed <= paths:
        return "uncovered_changes"
    result = subprocess.run(
        argv,
        cwd=root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )
    if result.returncode:
        return "check_failed"
    if snapshot(root)[0] != fingerprint:
        return "changed_during_check"
    sources = ", ".join(sorted(changed))
    if _SECRET.search(sources) or any(c in sources for c in "\r\n"):
        raise WritebackError("invalid_or_sensitive_source")
    content = (
        f"{summary}\nVerification: {label} passed (exit 0).\n"
        f"Source: {sources}; workspace diff SHA-256 {fingerprint}."
    )
    request_id = "codex-verified-" + digest(
        json.dumps([str(root), repo, session, fingerprint, label, summary]).encode()
    )
    write_state(path, {**proof, "state": "verified", "content": content, "request_id": request_id})
    return "verified"


def deliver(payload: dict[str, Any], state: Path, record: Callable[[dict[str, Any]], Any]) -> str:
    """只在当前快照仍匹配时写入，失败保留原请求以便重试。"""
    session = payload.get("session_id")
    cwd = payload.get("cwd")
    if not isinstance(session, str) or not isinstance(cwd, str) or not session or not cwd:
        return "no_evidence"
    root = Path(cwd).resolve()
    proof = read_proof(state, root, session)
    if not proof or proof["workspace"] != str(root):
        return "no_evidence"
    if proof.get("state") == "candidate":
        return "unverified"
    if snapshot(root)[0] != proof["snapshot"]:
        return "changed_since_check"
    receipt_path = state / (proof["request_id"] + ".receipt.json")
    if receipt_path.is_file():
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        if receipt.get("status") == "stored":
            return "already_stored"
    arguments = {
        "request_id": proof["request_id"],
        "session_id": session,
        "content": proof["content"],
        "repo": proof["repo"],
    }
    try:
        receipt = record(arguments)
        status = (
            "stored"
            if isinstance(receipt, dict) and receipt.get("stored") is True
            else "record_rejected"
        )
    except (WritebackError, OSError, subprocess.SubprocessError, ValueError, KeyError):
        status = "record_failed"
    write_state(receipt_path, {"status": status})
    return status


def _call_mcp(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """使用独立 MCP 子进程发起一次有界工具请求。"""
    messages: list[dict[str, Any]] = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "codex-verified-hook", "version": "0.1.0"},
            },
        },
        {"method": "notifications/initialized"},
        {
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": name,
                "arguments": arguments,
            },
        },
    ]
    response = subprocess.run(
        [
            os.environ.get("DMSA_CODING_MEMORY_PYTHON", sys.executable),
            "-m",
            "dmsa.mcp_server.coding_memory",
        ],
        input="".join(json.dumps({"jsonrpc": "2.0", **item}) + "\n" for item in messages),
        capture_output=True,
        encoding="utf-8",
        timeout=12,
        check=True,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    for line in response.stdout.splitlines():
        item = json.loads(line)
        if item.get("id") != 2:
            continue
        result = item.get("result", {})
        if not result.get("isError") and result.get("content"):
            return dict(json.loads(result["content"][0]["text"]))
    raise WritebackError("missing_mcp_result")


def record_mcp(arguments: dict[str, Any]) -> dict[str, Any]:
    """调用现有 record，由服务端用稳定请求标识消除重复。"""
    return _call_mcp("dmsa_coding_memory_record", arguments)


def main() -> int:
    """候选从文件读取，Stop 从 stdin 读取并始终放行。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage", "stop"))
    parser.add_argument("--enrollment", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--session", default=os.environ.get("CODEX_THREAD_ID", ""))
    parser.add_argument("--state", type=Path, default=Path.home() / ".dmsa/codex-writeback")
    args = parser.parse_args()
    try:
        if args.action == "stop":
            result = deliver(json.load(sys.stdin), args.state, record_mcp)
            LOG.warning("codex_writeback status=%s", result)
            return 0
        if args.enrollment is None or args.candidate is None:
            raise WritebackError("missing_candidate_or_enrollment")
        result = stage(
            Path.cwd().resolve(),
            args.session,
            args.state,
            json.loads(args.enrollment.read_text(encoding="utf-8")),
            json.loads(args.candidate.read_text(encoding="utf-8")),
        )
        LOG.warning("codex_writeback status=%s", result)
        return 0 if result == "verified" else 1
    except (
        WritebackError,
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        LOG.warning("codex_writeback error=%s", type(exc).__name__)
        return 0 if args.action == "stop" else 1


if __name__ == "__main__":
    sys.exit(main())
