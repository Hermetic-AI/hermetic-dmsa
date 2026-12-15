r"""05E 影子实验的真实模型实测: 本机推理端 + 临时库 + 合成任务.

用法 (在项目根执行):

    .venv\Scripts\python.exe tools\support_shadow_bench.py --model qwen3:4b --tasks 42
    .venv\Scripts\python.exe tools\support_shadow_bench.py --model qwen3:8b --tasks 42 --out x.json

模型只拿到临时编号与文字 (``Task.source``), 回包经程序校验: 合法的只在临时副本里对照,
不合法的拒绝, 迟到或超时的丢弃。真值由 ``support_shadow_cases`` 掌握, 只在打分时使用。
按分子分母列出处置、误停 / 漏停、波及的精确率与召回率、token、冷热延迟、触发率与每净
纠错的算力成本。本工具不建正式依赖、不改任何开关; 只写临时库与 ``--out`` 指定的文件。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from dmsa.memory import CodingMemory, SourceMessage  # noqa: E402
from dmsa.memory.coding.models import SearchPolicy  # noqa: E402
from dmsa.memory.kernel.support_nodes import Node, SupportError  # noqa: E402
from dmsa.memory.kernel.support_proposal import (  # noqa: E402
    PROTOCOL_VERSION,
    parse_proposal,
)
from dmsa.memory.kernel.support_shadow import (  # noqa: E402
    Task,
    clear_proposal_provider,
    make_task,
    register_proposal_provider,
    replay,
)
from dmsa.memory.kernel.support_shadow_replay import replay_copy, score  # noqa: E402
from tools.support_shadow_cases import Case, cases  # noqa: E402
from tools.support_shadow_model import PROMPT_VERSION, Ollama  # noqa: E402
from tools.support_shadow_report import markdown, samples, summarize  # noqa: E402

FORMAL = ("support_groups", "support_members", "support_decisions", "support_status")
LATE = "A late note arrives after the question was sent."


def snapshot(mem: CodingMemory) -> list[tuple[Any, ...]]:
    """正式依赖与状态的逐表快照 (证明影子回放不动正式证据)."""
    return [
        tuple(row)
        for table in FORMAL
        for row in mem.store.db.execute(f"SELECT * FROM {table} WHERE user_id='u'")
    ]


def world(folder: Path, item: Case) -> tuple[CodingMemory, Task]:
    """把一个合成任务写进临时库: 每行一条消息, 外加一句引用结论的下游决定 (旁观节点 W1)."""
    mem = CodingMemory(folder, policy=SearchPolicy(support_state=2))
    for label, text in item.lines.items():
        mem.add(label.lower(), "u", "s", [SourceMessage("user", text)])
    final = f"{item.final}\n{item.cite.format(item.lines['C'][:-1].lower())}"
    mem.add("final", "u", "s", [SourceMessage("user", final)])

    def line(request: str, text: str) -> str:
        row = mem.store.db.execute(
            "SELECT id FROM messages WHERE user_id='u' AND request_id=?", (request,)
        ).fetchone()
        return Node.line("u", str(row[0]), text).id

    order = sorted(item.lines)
    task = make_task(
        "u",
        line("c", item.lines["C"]),
        [line(label.lower(), item.lines[label]) for label in order if label[0] == "P"],
        [line(label.lower(), item.lines[label]) for label in order if label[0] == "R"],
        item.script,
        mem.store.revision("u"),
        time.strftime("%Y-%m-%d"),
        watch=[line("final", item.final)],
    )
    return mem, task


def truth(item: Case) -> dict[str, Any]:
    """评测端的真值: 每一步结论是否仍应交付, 以及应波及的临时编号."""
    return {"supported": list(item.supported), "impact": list(item.impact)}


def quality(item: Case, payload: object) -> dict[str, Any]:
    """提案质量: 依据组是否命中、漏掉几组、掺入几个无关前提、原件引用对不对 (对照真值)."""
    wanted = {frozenset(group) for group in item.groups}
    roots = dict(item.roots)
    try:
        proposal = parse_proposal(payload)
    except SupportError:
        return {
            "exact": 0,
            "missed": len(wanted),
            "extra": 0,
            "cited": 0,
            "noise": 0,
            "groups": len(wanted),
            "evidence": len(item.evidence),
        }
    offered = [
        frozenset(roots.get(member, member) for member in group) for group in proposal.groups
    ]
    true_members = set().union(*wanted)
    return {
        "exact": int(set(offered) == wanted),
        "missed": sum(1 for group in wanted if not any(group <= other for other in offered)),
        "extra": sum(len(other - true_members) for other in offered),
        "cited": len(set(proposal.evidence_ids) & set(item.evidence)),
        "noise": len(set(proposal.evidence_ids) - set(item.evidence)),
        "groups": len(wanted),
        "evidence": len(item.evidence),
    }


def run_case(
    folder: Path, item: Case, adapter: Ollama, probe: str, timeout_s: float, cold: bool
) -> dict[str, Any]:
    """跑一个任务: 造库, 冷启动探测先卸载模型, 按探测种类注入迟到或超时, 回放并打分."""
    mem, task = world(folder, item)
    before = snapshot(mem)
    if cold:
        adapter.unload()
    if probe == "stale":
        mem.add("late", "u", "s", [SourceMessage("user", LATE)])  # 回包到达前版本已前进
    try:
        result = replay(mem.store, task, timeout_s=0.05 if probe == "timeout" else timeout_s)
        conclusion = task.mapping["C"]
        states = replay_copy(mem.store, task, None)["states"]
        baseline = score({"conclusion": [step.get(conclusion) for step in states]}, truth(item))
        changed = snapshot(mem) != before
    finally:
        mem.close()
    mine = score(result, truth(item)) if result["action"] == "shadow_only" else dict(baseline)
    reply = next(
        (entry["payload"] for entry in adapter.replies if entry["task_id"] == task.key), None
    )
    return {
        "kind": item.kind,
        "probe": probe,
        "action": result["action"],
        "reason": result["reason"],
        "baseline": {key: baseline[key] for key in ("false_stops", "missed_stops")},
        "shadow": {key: mine[key] for key in ("false_stops", "missed_stops")},
        "impact": list(result.get("impact", ())),
        "wanted": list(item.impact),
        "drift": int(result.get("drift", 0)),
        "history_diff": int(result.get("history_diff", 0)),
        "conclusion": list(result.get("conclusion", ())),
        "formal_changed": int(changed),
        "quality": quality(item, reply),
        "reply": reply,
    }


def wait(adapter: Ollama) -> None:
    """等超时探测的后台调用收尾, 否则它们的 token 不会被计入."""
    deadline = time.monotonic() + 600
    while len(adapter.calls) + len(adapter.errors) < adapter.started:
        if time.monotonic() > deadline:
            break
        time.sleep(0.5)


def main() -> None:
    """解析参数, 逐任务回放, 汇总后打印 Markdown 并写 JSON."""
    parser = argparse.ArgumentParser(description="05E 影子实验的真实模型实测")
    parser.add_argument("--model", required=True, help="推理端上已存在的模型名")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--tasks", type=int, default=42)
    parser.add_argument("--seed", type=int, default=1214)
    parser.add_argument("--cold", type=int, default=3, help="前几个任务先卸载模型, 测冷启动")
    parser.add_argument("--timeout-s", type=float, default=120.0, help="等待回包的秒数")
    parser.add_argument("--out", default="", help="JSON 报告的落盘位置 (缺省在临时目录)")
    args = parser.parse_args()
    adapter = Ollama(args.base_url, args.model, args.seed, keep_alive=300)
    tag = adapter.fingerprint()
    model = f"{tag['model']}@{tag['digest'][:12]}"
    register_proposal_provider(adapter, model=model, prompt_version=PROMPT_VERSION)
    rows: list[dict[str, Any]] = []
    try:
        with tempfile.TemporaryDirectory() as scratch:
            for index, item in enumerate(cases(args.tasks, args.seed)):
                probe = "stale" if index % 7 == 6 else "timeout" if index % 11 == 10 else ""
                rows.append(
                    run_case(
                        Path(scratch) / f"w{index:03d}",
                        item,
                        adapter,
                        probe,
                        args.timeout_s,
                        cold=index < args.cold,
                    )
                )
    finally:
        clear_proposal_provider()
    wait(adapter)
    report = {
        "fingerprint": tag,
        "prompt_version": PROMPT_VERSION,
        "protocol": PROTOCOL_VERSION,
        "args": vars(args),
        "summary": summarize(rows, adapter.calls, len(adapter.errors)),
        "samples": samples(rows),
        "rows": rows,
        "calls": adapter.calls,
    }
    default = Path(tempfile.gettempdir()) / "dmsa05" / "shadow-bench.json"
    out = Path(args.out) if args.out else default
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(markdown(report, args))
    print(f"JSON 报告: {out}")


if __name__ == "__main__":
    main()
