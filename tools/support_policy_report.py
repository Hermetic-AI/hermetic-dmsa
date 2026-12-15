r"""05 证据状态层的可复算对照报告.

用法(在项目根执行):

    .venv\Scripts\python.exe tools\support_policy_report.py            # 全部规模
    .venv\Scripts\python.exe tools\support_policy_report.py --quick    # 只跑最小规模

输出四张表: 停用策略的误停 / 漏停对照、一次撤销后的传播成本 (增量同步 / 整体重算)、
读写开销 (Add 与 Search 延迟、写后首次检索时延) 与额外存储。全部使用临时库与合成
依赖图, 只统计当前路径能测到的量, 不推断外部 Agent 的任务成功率。
"""

from __future__ import annotations

import math
import random
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from dmsa.memory import CodingMemory, SourceMessage  # noqa: E402
from dmsa.memory.coding.models import SearchPolicy  # noqa: E402
from dmsa.memory.kernel.support_nodes import Node  # noqa: E402
from dmsa.memory.kernel.support_rebuild import rebuild_support  # noqa: E402


class Overhead(TypedDict):
    """读写开销的一行: 三组 (中位数, P95)、写后可见是否成立、support 表与库的字节."""

    add: tuple[float, float]
    search: tuple[float, float]
    first: tuple[float, float]
    holds: bool
    support: int
    db: int

CURRENT = "supported"
BLOCK = 4
SIZES = ((20, 10, False), (20, 10, True), (40, 20, False), (40, 20, True), (60, 36, False))
TRIALS = 12
ROUNDS = 30


def ms(started: float) -> float:
    """返回自 ``started`` 起经过的毫秒数."""
    return (time.perf_counter() - started) * 1000


def spread(samples: list[float]) -> tuple[float, float]:
    """返回 (中位数, P95) 毫秒."""
    ordered = sorted(samples)
    return statistics.median(ordered), ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def build(path: Path, width: int, depth: int, cross: bool) -> tuple[CodingMemory, list[list[str]]]:
    """分层依赖图: 每层 width 个结论, 各依赖下一层两个节点; 返回 (库, 各层节点 ID, 第 0 层是根).

    局部拓扑 (``cross=False``) 的环只在一个 4 宽的块内; 交叉拓扑的环横跨整层,
    每三个结论另有一个替代组。
    """
    mem = CodingMemory(path, policy=SearchPolicy(support_state=1))
    names = [[f"leaf {j:03d} statement." for j in range(width)]] + [
        [f"layer {i} conclusion {j:03d} holds." for j in range(width)]
        for i in range(1, depth + 1)
    ]
    lines = [line for layer in names for line in layer]
    mem.add("nodes", "u", "s", [SourceMessage("user", "\n".join(lines))])
    row = mem.store.db.execute(
        "SELECT id FROM messages WHERE user_id='u' AND request_id='nodes'"
    ).fetchone()
    mid = str(row[0])
    ids = [[Node.line("u", mid, text).id for text in layer] for layer in names]
    for i in range(1, depth + 1):
        for j in range(width):
            below, base = ids[i - 1], j // BLOCK * BLOCK
            ring = [below[j], below[(j + 1) % width if cross else base + (j + 1) % BLOCK]]
            groups = [ring]
            if cross and j % 3 == 0:
                groups.append([below[(j + 3) % width], below[(j + 5) % width]])
            for group in groups:
                mem.register_support("u", ids[i][j], group, origin="explicit")
    return mem, ids


def premises(ids: list[list[str]], width: int, i: int, j: int) -> list[str]:
    """交叉拓扑里第 i 层第 j 个结论的全部依据 (跨组合并)."""
    below = ids[i - 1]
    found = [below[j], below[(j + 1) % width]]
    if j % 3 == 0:
        found += [below[(j + 3) % width], below[(j + 5) % width]]
    return found


def any_source_states(
    ids: list[list[str]], width: int, depth: int, truth: dict[str, str]
) -> dict[str, str]:
    """对照规则「全部来源失效才停」: 跨组任一依据仍有效就保持有效, 逐层向上."""
    state = {node: truth[node] for node in ids[0]}
    for i in range(1, depth + 1):
        for j, node in enumerate(ids[i]):
            alive = any(state[item] == CURRENT for item in premises(ids, width, i, j))
            state[node] = CURRENT if alive else "withdrawn"
    return state


def accuracy(path: Path, width: int, depth: int) -> dict[str, int]:
    """随机撤销若干根, 以独立全量重算为真值, 比较三种停用策略的误停与漏停."""
    mem, ids = build(path, width, depth, True)
    conclusions = {node for layer in ids[1:] for node in layer}
    rng = random.Random(1214)
    report = dict.fromkeys(("checks", "live", "stop_all", "any_source", "grouped", "missed"), 0)
    sample: list[str] = []
    for _ in range(TRIALS):
        for node in sample:
            mem.decide_support("u", node, "restore", decided_by="bench")
        sample = rng.sample(ids[0], rng.randint(1, max(2, width // 4)))
        for node in sample:
            mem.decide_support("u", node, "withdraw", decided_by="bench")
        truth = {node: value[0].value for node, value in rebuild_support(mem.store.db, "u").items()}
        live = {node for node, state in truth.items() if state == CURRENT}
        report["checks"] += len(conclusions)
        report["live"] += len(live & conclusions)
        report["stop_all"] += len(live & conclusions)  # 全停: 出现过撤销就全部停
        states = any_source_states(ids, width, depth, truth)
        kept = {node for node in conclusions if states[node] == CURRENT}
        report["any_source"] += len(kept - live)
        mem.sync_support("u")
        indexed = {
            str(row[0])
            for row in mem.store.db.execute(
                "SELECT node FROM support_current WHERE user_id='u' AND state=?", (CURRENT,)
            )
        }
        report["grouped"] += len((live & conclusions) - indexed)
        report["missed"] += len((indexed & conclusions) - live)
        assert mem.verify_support_index("u")["consistent"] is True
    mem.close()
    return report


def cost(path: Path, width: int, depth: int, cross: bool) -> list[tuple[str, int, float, float]]:
    """一次撤销后的传播成本: 返回 (位置, 触达, 增量同步毫秒, 整体重算加落盘毫秒), 取 5 次中位数."""
    mem, ids = build(path, width, depth, cross)
    mem.sync_support("u")
    rows: list[tuple[str, int, float, float]] = []
    targets = (("根", ids[0][0]), ("中层", ids[depth // 2][0]), ("顶层", ids[depth][0]))
    for name, node in targets:
        sync: list[float] = []
        rebuild: list[float] = []
        touched = 0
        for _ in range(5):
            mem.decide_support("u", node, "withdraw", decided_by="bench")
            started = time.perf_counter()
            report = mem.sync_support("u")
            sync.append(ms(started))
            mem.store.db.execute("BEGIN IMMEDIATE")
            started = time.perf_counter()
            rebuild_support(mem.store.db, "u", persist=True)
            rebuild.append(ms(started))
            mem.store.db.commit()
            touched = int(report["touched"])
            mem.decide_support("u", node, "restore", decided_by="bench")
            mem.sync_support("u")
        rows.append((name, touched, statistics.median(sync), statistics.median(rebuild)))
    mem.close()
    return rows


def support_bytes(mem: CodingMemory) -> int:
    """证据状态层各表的逻辑字节数 (各列按 BLOB 取长度求和, 不含页开销与索引)."""
    db = mem.store.db
    tables = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'support_%'"
    ).fetchall()
    used = 0
    for (table,) in tables:
        columns = [str(row[1]) for row in db.execute(f"PRAGMA table_info({table})")]
        sizes = "+".join(f"LENGTH(CAST({column} AS BLOB))" for column in columns)
        used += int(db.execute(f"SELECT COALESCE(SUM({sizes}),0) FROM {table}").fetchone()[0])
    return used


def overhead(path: Path, switch: int) -> Overhead:
    """读写开销: Add 与 Search 延迟、写后首次检索时延 (含惰性物化) 与额外存储."""
    mem = CodingMemory(path, policy=SearchPolicy(support_state=switch))
    adds: list[float] = []
    for index in range(ROUNDS):
        message = SourceMessage("user", f"Note {index:03d}: the weekly sync covers release notes.")
        started = time.perf_counter()
        mem.add(f"n{index}", "u", "s", [message])
        adds.append(ms(started))
    searches: list[float] = []
    for index in range(ROUNDS):
        started = time.perf_counter()
        mem.search(f"weekly sync release notes {index:03d}", "u", 5)
        searches.append(ms(started))
    # 写后可见: 每轮写入一条新政策, 紧接着写入它的取消。取消写入后的第一次检索, 开关
    # 打开时必须已经不交付旧政策 (惰性物化在这一次检索里完成), 关闭时照旧交付。
    first: list[float] = []
    holds = True
    for index in range(ROUNDS):
        allows = SourceMessage("user", f"Policy {index:03d} allows travel.")
        cancelled = SourceMessage("user", f"Policy {index:03d} was cancelled last week.")
        mem.add(f"p{index}", "u", "s", [allows])
        mem.add(f"c{index}", "u", "s", [cancelled])
        started = time.perf_counter()
        hits = mem.search(f"Policy {index:03d} travel", "u", 5)
        first.append(ms(started))
        stale = any(f"Policy {index:03d} allows" in hit.content for hit in hits)
        holds = holds and (stale if switch == 0 else not stale)
    pages = int(mem.store.db.execute("PRAGMA page_count").fetchone()[0])
    pages *= int(mem.store.db.execute("PRAGMA page_size").fetchone()[0])
    used = support_bytes(mem)
    mem.close()
    return {
        "add": spread(adds),
        "search": spread(searches),
        "first": spread(first),
        "holds": holds,
        "support": used,
        "db": pages,
    }


def pair(values: tuple[float, float]) -> str:
    """把 (中位数, P95) 排成表格单元."""
    return f"{values[0]:.2f} / {values[1]:.2f}"


def main() -> None:
    """打印四张表."""
    quick = "--quick" in sys.argv
    scratch = Path(tempfile.gettempdir()) / "dmsa-support-report"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    print("## 停用策略对照 (交叉拓扑, 真值 = 独立全量重算, 12 轮随机撤销根节点)\n")
    print("| 图 | 结论核对 | 仍有效 | 全停 误停 | 全部来源失效才停 漏停 | 分组 误停 / 漏停 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for width, depth in (((20, 10),) if quick else ((20, 10), (40, 20))):
        item = accuracy(scratch / f"acc-{width}x{depth}", width, depth)
        print(
            f"| 交叉 {width}×{depth} | {item['checks']} | {item['live']} | {item['stop_all']} "
            f"| {item['any_source']} | {item['grouped']} / {item['missed']} |"
        )
    print("\n## 一次撤销后的传播成本 (5 次中位数, 毫秒)\n")
    print("| 图 | 节点 | 撤销位置 → 触达 | 增量同步 (含落盘) | 整体重算 + 落盘 |")
    print("| --- | ---: | --- | ---: | ---: |")
    for width, depth, cross in (SIZES[:2] if quick else SIZES):
        label = "交叉" if cross else "局部"
        for name, touched, sync, rebuild in cost(
            scratch / f"cost-{width}-{depth}-{int(cross)}", width, depth, cross
        ):
            nodes = width * (depth + 1)
            print(
                f"| {label} {width}×{depth} | {nodes} | {name} → {touched} "
                f"| {sync:.2f} | {rebuild:.2f} |"
            )
    print(f"\n## 读写开销 ({ROUNDS} 次, 毫秒)\n")
    print(
        "| support_state | Add P50 / P95 | Search P50 / P95 | 写后首次检索 P50 / P95 "
        "| 写后首次检索符合预期 | support 表字节 | 库字节 |"
    )
    print("| --- | ---: | ---: | ---: | --- | ---: | ---: |")
    for switch in (0, 1):
        io = overhead(scratch / f"io-{switch}", switch)
        print(
            f"| {switch} | {pair(io['add'])} | {pair(io['search'])} | {pair(io['first'])} "
            f"| {io['holds']} | {io['support']} | {io['db']} |"
        )
    print("\nofficial_score: null · 本地代理指标; 合成依赖图, 不估计真实分布。")
    shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
