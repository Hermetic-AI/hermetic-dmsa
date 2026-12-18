"""用独立新库复放固定读写周期，分离无探针计时和嵌套归因。"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from typing import Any, TypeVar
from unittest.mock import patch

from audit05 import QUERY, ROWS, USER, decide, link, policy, put

from dmsa.memory import CodingMemory
from dmsa.memory.coding import search_flow, storage_write
from dmsa.memory.kernel import support_gate

T = TypeVar("T")
Sample = dict[str, int]


def stats(values: list[int]) -> dict[str, float | int]:
    """从纳秒原始记录求中位数及最近秩的高分位，输出毫秒。"""
    return {
        "n": len(values),
        "p50": median(values) / 1e6,
        "p95": sorted(values)[ceil(len(values) * 0.95) - 1] / 1e6,
        "total": sum(values) / 1e6,
    }


class Timer:
    """只包装调用点，不改参数或返回值。"""

    def __init__(self) -> None:
        """分别记录每周期和每次查询的内层开销。"""
        self.sample: Sample = {}
        self.phase = "setup"

    def timed(self, name: str, fn: Callable[..., T], *args: Any) -> T:
        """按同类操作累计耗时。"""
        start = perf_counter_ns()
        result = fn(*args)
        elapsed = perf_counter_ns() - start
        self.sample[name] = self.sample.get(name, 0) + elapsed
        return result

    def wrap(self, name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        """计入指定阶段的子调用次数与时间。"""

        def capture(*args: Any, **kwargs: Any) -> Any:
            """保持原调用语义并采集同步分支。"""
            key = self.phase + "_" + name
            start = perf_counter_ns()
            result = fn(*args, **kwargs)
            elapsed = perf_counter_ns() - start
            self.sample[key] = self.sample.get(key, 0) + elapsed
            count = key + "_calls"
            self.sample[count] = self.sample.get(count, 0) + 1
            if name == "sync":
                self.sample[self.phase + "_touched"] = result.touched
                self.sample[self.phase + "_rebuilt"] = int(result.rebuilt)
            return result

        return capture

    @contextmanager
    def trace(self, enabled: bool) -> Iterator[None]:
        """只在第二份库中测内层耗时，退出时还原进程内引用。"""
        with ExitStack() as stack:
            if enabled:
                for module, attr, label in (
                    (search_flow, "sync_support", "sync"),
                    (support_gate, "resolve_support", "solve"),
                    (storage_write, "index_claims", "claims"),
                ):
                    stack.enter_context(
                        patch.object(module, attr, self.wrap(label, getattr(module, attr)))
                    )
            yield


def bench(path: Path, level: int, noise: int, cycles: int, hot: int, trace: bool) -> dict[str, Any]:
    """每周期新增一条无关消息并切换根状态，先查一次再热查。"""
    selected = policy(level)
    mem = CodingMemory(path, policy=selected)
    timer = Timer()
    samples: list[Sample] = []
    reads: list[Sample] = []
    failures: list[str] = []
    checks: list[dict[str, Any]] = []
    try:
        assert mem.policy == selected
        for i in range(noise):
            put(mem, f"n{i}", f"蓝鲸图书馆档案编号 {i:06d}。")
        for key, text in ROWS.items():
            put(mem, key, text)
        link(mem, "root")
        initial = mem.search(QUERY, USER, 5)
        assert any(ROWS["tip"] in h.content for h in initial)
        count = mem.store.db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        assert count == noise + len(ROWS)
        with timer.trace(trace):
            for i in range(cycles):
                timer.sample = {}
                timer.phase = "add"
                timer.timed("add", put, mem, f"b{i}", f"蓝鲸图书馆书架位置 {i:06d}。")
                action = "restore" if i % 2 else "withdraw"
                timer.timed("decision", decide, mem, "root", action)
                base = timer.sample
                hot_total = 0
                for j in range(hot + 1):
                    timer.phase = "hot" if j else "first"
                    timer.sample = {}
                    hits = timer.timed("search", mem.search, QUERY, USER, 5)
                    bodies = [h.content for h in hits]
                    expected = level == 0 or action == "restore"
                    if (
                        not any(ROWS["alt"] in t for t in bodies)
                        or any(ROWS["tip"] in t for t in bodies) != expected
                    ):
                        failures.append(f"cycle={i},read={j},hits={bodies}")
                    if j:
                        reads.append(timer.sample)
                        hot_total += timer.sample["search"]
                    else:
                        base.update(timer.sample)
                base["cycle"] = base["add"] + base["decision"] + base["search"] + hot_total
                samples.append(base)
                if level == 2 and trace:
                    review = mem.verify_support_index(USER)
                    checks.append(review)
                    if not review["consistent"]:
                        failures.append(f"cycle={i},index={review}")
        index = mem.verify_support_index(USER) if level == 2 else None
        if index and not index["consistent"]:
            failures.append(str(index))
        summary = {
            k: stats([s[k] for s in samples]) for k in ("add", "decision", "search", "cycle")
        }
        summary["hot"] = stats([s["search"] for s in reads])
        calls = {}
        if trace:
            for key, data in (
                ("add_claims", samples),
                ("first_sync", samples),
                ("first_solve", samples),
                ("hot_sync", reads),
                ("hot_solve", reads),
            ):
                n = sum(s.get(key + "_calls", 0) for s in data)
                calls[key] = n
                if n:
                    summary[key] = stats([s.get(key, 0) for s in data])
                if bool(n) != (
                    key == "add_claims" or level == 2 or (level == 1 and key.endswith("solve"))
                ):
                    failures.append(f"unexpected {key} calls={n}")
        return {
            "policy": asdict(mem.policy),
            "level": level,
            "trace": trace,
            "noise": noise,
            "chunks_start": count,
            "chunks_end": mem.store.db.execute("SELECT count(*) FROM chunks").fetchone()[0],
            "checks": checks,
            "failures": failures,
            "ms": summary,
            "calls": calls,
            "index": index,
            "cycles_ns": samples,
            "hot_ns": reads,
        }
    finally:
        mem.close()
