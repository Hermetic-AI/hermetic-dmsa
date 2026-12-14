"""从已写入的补丁、显式调用和验证原文生成可追溯的修改位置。"""

import re
from collections import defaultdict
from collections.abc import Mapping
from pathlib import PurePosixPath

from dmsa.memory.adapters.code import patches
from dmsa.memory.adapters.source_bindings import source_locations as source_locations
from dmsa.memory.adapters.source_witness import PREFIX, SourceWitness, parse_witness
from dmsa.memory.adapters.test_contracts import contract_note
from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.coding.models import SourceMessage
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.coding.trust_store import evicted_ids
from dmsa.memory.kernel.behavior_replay import behavior_note
from dmsa.memory.kernel.historical_test import historical_test
from dmsa.memory.kernel.selector import CHECK

FRAME = re.compile(r'^  File "([\w./-]+\.py)", line \d+, in ([\w]+)$')


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@[^\n]*$", re.M)


def _postimage(body: str) -> str:
    """只解析能独立成模块的完整连续 hunk，不跨省略的源码猜绑定关系。"""
    lines: list[str] = []
    headers = list(HUNK.finditer(body))
    origin = int(headers[0][3]) if headers else 1
    for index, head in enumerate(headers):
        first, count = int(head[3]), int(head[4] or 1)
        if first != origin + len(lines):
            return ""
        end = headers[index + 1].start() if index + 1 < len(headers) else len(body)
        rows = body[head.end() : end].splitlines()[1:]
        after = [line[1:] for line in rows if line.startswith((" ", "+"))]
        before = sum(line.startswith((" ", "-")) for line in rows)
        if len(after) != count or before != int(head[2] or 1):
            return ""
        lines.extend(after)
    return "\n".join(lines)


def _locations(text: str, role: str = "assistant") -> dict[str, set[str]]:
    """只认补丁中的定义；跨文件连接要求显式导入和直接调用。"""
    found: dict[str, set[str]] = {}
    # 只连一次真实工具堆栈中相邻的两帧。省略符、外部文件和新栈打断连接。
    if role == "tool":
        previous = ""
        in_stack = False
        for line in text.splitlines():
            if line in ("[observed call stack]", "Traceback (most recent call last):"):
                previous, in_stack = "", True
                continue
            frame = FRAME.fullmatch(line)
            if (
                in_stack
                and frame
                and not PurePosixPath(frame[1]).is_absolute()
                and ".." not in PurePosixPath(frame[1]).parts
            ):
                key = f"{frame[1]}::{frame[2]}"
                found.setdefault(key, set())
                if previous and previous.partition("::")[0] != frame[1]:
                    found[previous].add(key)
                previous = key
            elif not line.startswith("    ") or line.strip().startswith("..."):
                previous, in_stack = "", False
    for patch in patches(SourceMessage("assistant", text), 0):
        path = PurePosixPath(patch.path)
        if path.suffix != ".py" or path.is_absolute() or ".." in path.parts or ":" in patch.path:
            continue
        source = patch.body
        if patch.language == "diff":
            for match in re.finditer(
                r"^(?:@@ [^\n]*? @@ |[+ ])(?:async )?def (\w+)\(", patch.body, re.M
            ):
                found.setdefault(f"{path}::{match[1]}", set())
            source = _postimage(patch.body)
            if not source:
                continue
        for location, targets in source_locations(path, source).items():
            found.setdefault(location, set()).update(targets)
    return found


def _check(store: CodingStore, scope: str, cid: str, location: str, as_of: AsOf | None) -> str:
    clause, params = as_of_filter("c", as_of)
    for card, check_id, line, patch_text in store.db.execute(
        "SELECT a.card,b.chunk,substr(c.text,b.start-c.start+1,b.end-b.start),"
        "substr(p.text,a.start-p.start+1,a.end-a.start) "
        "FROM evidence_fields a "
        "JOIN chunks p ON p.user_id=a.user_id AND p.id=a.chunk "
        "JOIN evidence_fields b ON b.user_id=a.user_id AND b.card=a.card "
        "JOIN episode_versions v ON v.user_id=a.user_id AND v.card=a.card "
        "JOIN chunks c ON c.user_id=b.user_id AND c.id=b.chunk "
        "WHERE a.user_id=? AND a.chunk=? AND a.field='patch' AND b.field='validation' AND v.path=? "
        + clause
        + " ORDER BY v.opened DESC,b.start LIMIT 12",
        (scope, cid, location.partition("::")[0], *params),
    ):
        if location not in _locations(patch_text) or evicted_ids(store.db, scope, (card, check_id)):
            continue
        visible = store.rows_by_ids(scope, (card,), as_of)
        tests = CHECK.findall(line)
        state = line_verdict(line)
        if (
            visible
            and visible[0]["outcome"] == "reported_success"
            and len(tests) == 1
            and state == "PASSED"
        ):
            return f"{tests[0]} {state} @{check_id}"
    return "missing"


def history_chain(
    store: CodingStore,
    scope: str,
    ranked: list[tuple[str, float, Mapping[str, object]]],
    query: str,
    mode: int,
    as_of: AsOf | None,
) -> str:
    """按查询选择一个入口，以历史定义复核目标，缺少的位置显式留空。"""
    words = set(re.findall(r"[a-zA-Z_]\w{2,}", query.lower()))
    locations: dict[str, list[str]] = defaultdict(list)
    choices = []
    witnesses: dict[str, list[tuple[str, SourceWitness]]] = defaultdict(list)
    for i, (cid, _, row) in enumerate(ranked[:32]):
        if row["role"] not in ("assistant", "tool"):
            continue
        body = str(row["text"])
        if body.startswith(PREFIX):
            witness = parse_witness(body) if mode == 2 and row["role"] == "tool" else None
            if witness is None or witness.caller.partition("::")[2].lower() not in words:
                continue
            witnesses[witness.caller].append((cid, witness))
            parsed = {witness.caller: {witness.target}}
        else:
            parsed = _locations(body, str(row["role"]))
        for label, targets in parsed.items():
            if not body.startswith(PREFIX):
                locations[label].append(cid)
            symbol = label.split("::")[1].lower()
            stem = PurePosixPath(label.partition("::")[0]).stem.lower()
            terms = {symbol, *symbol.split("_"), stem} - {
                "get",
                "set",
                "test",
                "init",
                "__init__",
                "add",
                "fix",
            }
            overlap = len(terms & words)
            choices.append((-overlap, i, label, cid, targets))
    historic = historical_test(ranked, query) if mode == 2 else ""
    if mode == 2:
        historic = contract_note(store.db, scope, ranked, query, as_of) + historic
    replay = ""
    receipts = [
        e
        for e in ranked[:32]
        if mode == 2
        and e[2]["role"] == "tool"
        and str(e[2]["text"]).startswith("[behavior-replay v1]")
    ]
    if receipts:
        # 切片尾部可能藏有矛盾或非法行；只有完整消息可以作实测回执。
        marks = ",".join("?" for _ in receipts)
        complete = {
            row[0]
            for row in store.db.execute(
                "SELECT c.id FROM chunks c JOIN messages m "
                "ON m.id=c.message_id AND m.user_id=c.user_id "
                f"WHERE c.user_id=? AND c.id IN ({marks}) AND c.start=0 AND c.text=m.content",
                (scope, *(e[0] for e in receipts)),
            )
        }
        replay = behavior_note([e for e in receipts if e[0] in complete], query)
    if not choices and not historic and not replay:
        return ""
    if not choices or not any(choice[0] for choice in choices):
        return (
            "[history-chain]\n"
            + replay
            + "entry=missing\n"
            + ("implementation=missing\npatch_check=missing\n" + historic if mode == 2 else "")
        )
    _, _, entry, cid, targets = min(choices, key=lambda x: x[:4])
    prefix = f"[history-chain]\n{replay}entry={entry} @{cid}\n"
    if mode == 1:
        return prefix
    # 只有题面明确点名入口时才优先使用历史静态边，两端必须来自同一条工具观测。
    linked = witnesses.get(entry, [])
    if linked:
        wid, edge = linked[0]
        return (
            f"[history-chain]\n{replay}entry={entry} @{wid}\n"
            f"implementation={edge.target} @{wid}\npatch_check=missing\n"
            f"static_source={edge.revision} call_line={edge.call_line} "
            f"definition_line={edge.target_line}\n" + historic
        )
    impl = "missing"
    check = "missing"
    for target in sorted(targets):
        ids = locations.get(target, [])
        if not ids:
            clause, params = as_of_filter("c", as_of)
            rows = store.db.execute(
                "SELECT c.id,c.text FROM code_relations r JOIN chunks c ON c.id=r.chunk_id "
                "AND c.user_id=r.user_id WHERE r.user_id=? AND r.rel_type='defines_at' "
                "AND r.target=? AND c.role IN ('assistant','tool') "
                + clause
                + " ORDER BY c.id LIMIT 12",
                (scope, target, *params),
            )
            ids = [k for k, body in rows if target in _locations(body)]
        excluded = evicted_ids(store.db, scope, ids)
        valid = next((k for k in ids if k not in excluded), None)
        if valid:
            impl = f"{target} @{valid}"
            check = _check(store, scope, valid, target, as_of)
            break
    if check == "missing":
        check = _check(store, scope, cid, entry, as_of)
    return (
        prefix
        + f"implementation={impl}\npatch_check={check}\n"
        + (historic if check == "missing" else "")
    )
