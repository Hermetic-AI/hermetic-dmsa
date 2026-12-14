"""评测任务排队：入队、参数矩阵批量入队与并发 1 的工作线程。

队列复用 :class:`~dmsa.console.services.job_runner.JobManager` 的锁：判忙、启动
与状态落盘在同一个临界区内完成，因此并发 1 不会被并发请求破坏。
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

from dmsa.console.services.job_matrix import plan_matrix
from dmsa.console.services.job_store import (
    DEFAULT_MAX_JOBS,
    FAILED,
    QUEUED,
    JobRecord,
)
from dmsa.console.services.job_templates import build_argv
from dmsa.errors import ConsoleJobError
from dmsa.observability import get_logger

if TYPE_CHECKING:
    from dmsa.console.services.job_runner import JobManager

_logger = get_logger("dmsa.console.job_queue")

QUEUE_POLL_SECONDS = 0.02


class JobQueue:
    """按入队顺序串行启动评测任务；同一时间只允许一个任务在跑。"""

    def __init__(self, manager: JobManager) -> None:
        """保存管理器引用并准备队列状态。"""
        self._manager = manager
        self._ids: list[str] = []
        self._draining = False

    def enqueue(self, template: str, params: dict[str, Any]) -> dict[str, Any]:
        """校验参数并把评测任务放进队列，空闲时由工作线程启动。"""
        manager = self._manager
        manager.require_benchmarks()
        argv, normalized = build_argv(template, params, manager.settings)
        return self._push(template, argv, normalized, None)

    def enqueue_matrix(
        self,
        template: str,
        base: dict[str, Any],
        grid: dict[str, list[Any]],
        max_jobs: int = DEFAULT_MAX_JOBS,
    ) -> dict[str, Any]:
        """按参数矩阵批量入队；非法组合只进 ``rejected``，绝不抛错。"""
        manager = self._manager
        manager.require_benchmarks()
        accepted, rejected = plan_matrix(template, base, grid, max_jobs, self._validate)
        batch_id = manager.new_id()
        jobs = [self._push(template, argv, params, batch_id) for argv, params in accepted]
        return {"jobs": jobs, "count": len(jobs), "rejected": rejected}

    def position(self, job_id: str) -> int | None:
        """返回 1 起始的排队位置；不在队列里时返回 None。"""
        with self._manager.lock:
            return self._ids.index(job_id) + 1 if job_id in self._ids else None

    def drop(self, job_id: str) -> bool:
        """把任务移出队列；返回是否真的移除了。"""
        with self._manager.lock:
            if job_id not in self._ids:
                return False
            self._ids.remove(job_id)
            return True

    def _push(
        self, template: str, argv: list[str], params: dict[str, Any], batch_id: str | None
    ) -> dict[str, Any]:
        """创建排队记录、落盘并唤醒工作线程。"""
        manager = self._manager
        now = time.time()
        with manager.lock:
            record = JobRecord(
                job_id=manager.new_id(),
                kind="process",
                name=template,
                status=QUEUED,
                argv=tuple(argv),
                params=params,
                started_at=now,
                queued_at=now,
                log_path=manager.log_path(),
                batch_id=batch_id,
            )
            manager.register(record)
            self._ids.append(record.job_id)
            snapshot = manager.snapshot(record)
        self._wake()
        return snapshot

    def _wake(self) -> None:
        """保证只有一个工作线程在消费队列。"""
        with self._manager.lock:
            if self._draining:
                return
            self._draining = True
        threading.Thread(target=self._drain, daemon=True, name="console-job-queue").start()

    def _drain(self) -> None:
        """串行消费队列：空闲时启动下一个排队任务并等它结束。"""
        manager = self._manager
        while True:
            started: JobRecord | None = None
            with manager.lock:
                if not self._ids:
                    self._draining = False
                    return
                if not manager.busy():
                    record = manager.jobs[self._ids.pop(0)]
                    try:
                        manager.start_process(record)
                        started = record
                    except ConsoleJobError as exc:
                        _logger.warning("queued console job cannot start", error=exc.message)
                        manager.update(
                            record, status=FAILED, error=exc.message, finished_at=time.time()
                        )
            if started is None:
                time.sleep(QUEUE_POLL_SECONDS)
                continue
            manager.await_process(started)

    def _validate(self, template: str, params: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
        """按当前设置校验模板参数并返回 ``(argv, 规范化参数)``。"""
        return build_argv(template, params, self._manager.settings)
