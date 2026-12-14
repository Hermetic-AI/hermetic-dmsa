"""后台任务执行器：白名单评测子进程、进程内调用任务与历史记录。

同一时间只允许一个任务运行；子进程固定 ``shell=False`` 且 argv 完全由
:mod:`dmsa.console.services.job_templates` 构造，调用方无法注入命令。
任务记录同步落盘到 :mod:`dmsa.console.services.job_store`，排队与批量入队交给
:mod:`dmsa.console.services.job_queue`。
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dmsa.console.services.job_queue import JobQueue
from dmsa.console.services.job_store import (
    CANCELLED,
    DEFAULT_MAX_JOBS,
    FAILED,
    MAX_LOG_CHUNK,
    RUNNING,
    STATUSES,
    SUCCEEDED,
    JobRecord,
    JobStore,
    append_log,
    load_records,
    read_log,
)
from dmsa.console.services.job_templates import (
    benchmarks_available,
    build_argv,
    describe_templates,
)
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError, ConsoleJobError
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.jobs")


class JobManager:
    """管理控制台后台任务：进程任务、进程内任务与串行队列。"""

    def __init__(self, settings: ConsoleSettings) -> None:
        """保存设置、加载历史记录并挂上排队队列。"""
        self.settings = settings
        self.lock = threading.RLock()
        self.jobs: dict[str, JobRecord] = {}
        self._store = JobStore(settings.jobs_root / "jobs.sqlite")
        self._queue = JobQueue(self)
        for record in load_records(self._store):
            self.jobs[record.job_id] = record

    def templates(self) -> list[dict[str, Any]]:
        """返回可启动的模板清单。"""
        return describe_templates()

    def launch(self, template: str, params: dict[str, Any]) -> dict[str, Any]:
        """按模板立即启动评测子进程；已有任务在跑时拒绝。"""
        self.require_benchmarks()
        argv, normalized = build_argv(template, params, self.settings)
        with self.lock:
            self._ensure_idle()
            record = JobRecord(
                job_id=self.new_id(),
                kind="process",
                name=template,
                argv=tuple(argv),
                params=normalized,
                log_path=self.log_path(),
            )
            self.start_process(record)
            self.register(record)
            snapshot = self.snapshot(record)
        _logger.info("console job started", job_id=record.job_id, template=template)
        threading.Thread(
            target=self.await_process, args=(record,), daemon=True, name=f"job-{record.job_id}"
        ).start()
        return snapshot

    def launch_callable(self, name: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        """在后台线程里执行进程内任务（如策略进化）。"""
        with self.lock:
            self._ensure_idle()
            record = JobRecord(
                job_id=self.new_id(), kind="callable", name=name, log_path=self.log_path()
            )
            self.register(record)
            snapshot = self.snapshot(record)
        _logger.info("console callable job started", job_id=record.job_id, job_name=name)
        threading.Thread(
            target=self._run_callable, args=(record, fn), daemon=True, name=f"job-{record.job_id}"
        ).start()
        return snapshot

    def enqueue(self, template: str, params: dict[str, Any]) -> dict[str, Any]:
        """校验参数并把评测任务放进队列，空闲时由工作线程启动。"""
        return self._queue.enqueue(template, params)

    def enqueue_matrix(
        self,
        template: str,
        base: dict[str, Any],
        grid: dict[str, list[Any]],
        max_jobs: int = DEFAULT_MAX_JOBS,
    ) -> dict[str, Any]:
        """按参数矩阵批量入队；非法组合只进 ``rejected``，绝不抛错。"""
        return self._queue.enqueue_matrix(template, base, grid, max_jobs)

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        """返回全部任务快照（含排队与历史任务），按启动时间倒序。"""
        if status is not None and status not in STATUSES:
            raise ConsoleError(f"unknown job status: {status}")
        with self.lock:
            records = [item for item in self.jobs.values() if status in (None, item.status)]
        ordered = sorted(records, key=lambda item: item.started_at, reverse=True)
        return [self.snapshot(record) for record in ordered]

    def get(self, job_id: str) -> dict[str, Any]:
        """返回单个任务快照。"""
        return self.snapshot(self._record(job_id))

    def log(self, job_id: str, offset: int = 0, limit: int = MAX_LOG_CHUNK) -> dict[str, Any]:
        """从指定偏移读取日志片段。"""
        return read_log(self._record(job_id).log_path, offset, limit)

    def cancel(self, job_id: str) -> dict[str, Any]:
        """终止运行中的子进程任务；排队中的任务直接出队，不产生进程。"""
        record = self._record(job_id)
        with self.lock:
            if self._queue.drop(job_id):
                self.update(record, status=CANCELLED, finished_at=time.time())
                return self.snapshot(record)
            with record.lock:
                if record.status != RUNNING:
                    raise ConsoleJobError("job is not running")
                if record.process is None:
                    raise ConsoleJobError("in-process jobs cannot be cancelled")
                process = record.process
            self.update(record, status=CANCELLED, finished_at=time.time())
        process.terminate()
        return self.snapshot(record)

    def close(self) -> None:
        """终止仍在运行的子进程。"""
        with self.lock:
            records = list(self.jobs.values())
        for record in records:
            process = record.process
            if process is not None and process.poll() is None:
                process.terminate()

    def require_benchmarks(self) -> None:
        """仓库根下没有 benchmarks 包时拒绝启动并给出提示。"""
        if not benchmarks_available(self.settings):
            raise ConsoleJobError(
                "benchmarks package not found under repo_root; "
                "run the console from a repository checkout"
            )

    def register(self, record: JobRecord) -> None:
        """登记任务并落盘初始状态；调用方必须持有管理器锁。"""
        self.jobs[record.job_id] = record
        self._persist(record.apply({}))

    def new_id(self) -> str:
        """生成不可预测的任务 ID。"""
        return f"{int(time.time())}-{secrets.token_hex(4)}"

    def log_path(self) -> Path:
        """返回新任务的日志路径（目录由任务历史库负责创建）。"""
        return self.settings.jobs_root / f"{self.new_id()}.log"

    def snapshot(self, record: JobRecord) -> dict[str, Any]:
        """返回带排队位置的任务快照。"""
        return record.snapshot(self._queue.position(record.job_id))

    def busy(self) -> bool:
        """判断是否有任务正在运行。"""
        return any(record.status == RUNNING for record in self.jobs.values())

    def update(self, record: JobRecord, **changes: Any) -> None:
        """在记录锁内应用字段变更并落盘。"""
        self._persist(record.apply(changes))

    def start_process(self, record: JobRecord) -> None:
        """启动子进程并把记录置为运行中；调用方必须保证当前没有任务在跑。"""
        log_path = record.log_path
        assert log_path is not None
        try:
            handle = log_path.open("wb")
        except OSError as exc:
            raise ConsoleJobError("cannot open console job log") from exc
        try:
            process = subprocess.Popen(
                [sys.executable, *record.argv],
                cwd=self.settings.repo_root,
                stdout=handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                shell=False,
                env=os.environ,
            )
        except OSError as exc:
            raise ConsoleJobError("cannot start benchmark process") from exc
        finally:
            handle.close()
        self.update(record, status=RUNNING, started_at=time.time(), process=process)

    def await_process(self, record: JobRecord) -> None:
        """等待子进程结束并落状态。"""
        process = record.process
        if process is None:  # pragma: no cover - 防御
            return
        code = process.wait()
        row = record.finish_process(code)
        self._persist(row)
        _logger.info(
            "console job finished",
            job_id=record.job_id,
            exit_code=code,
            status=str(row["status"]),
        )

    def _run_callable(self, record: JobRecord, fn: Callable[[], dict[str, Any]]) -> None:
        """执行进程内任务并记录结果或错误类型。"""
        try:
            result = fn()
        except Exception as exc:  # 后台线程必须兜住所有异常，不能让线程静默死掉
            append_log(record.log_path, f"{type(exc).__name__}: {exc}\n")
            self.update(record, status=FAILED, error=type(exc).__name__, finished_at=time.time())
            _logger.error(
                "console callable job failed",
                job_id=record.job_id,
                error_type=type(exc).__name__,
            )
            return
        payload = result if isinstance(result, dict) else {"value": result}
        # 先落日志再改状态：等待方看到非 running 时日志必须已经可读。
        text = json.dumps(payload, ensure_ascii=False, default=str)[:MAX_LOG_CHUNK]
        append_log(record.log_path, text)
        self.update(record, result=payload, status=SUCCEEDED, finished_at=time.time())

    def _persist(self, row: dict[str, Any]) -> None:
        """落盘任务记录；历史写入失败只记日志，不影响任务本身。"""
        try:
            self._store.save(row)
        except ConsoleError as exc:
            _logger.warning("console job history write failed", error_type=type(exc).__name__)

    def _ensure_idle(self) -> None:
        """保证同一时间只有一个任务在跑。"""
        if self.busy():
            raise ConsoleJobError("another console job is still running")

    def _record(self, job_id: str) -> JobRecord:
        """按 ID 取任务；未知 ID 报错。"""
        with self.lock:
            record = self.jobs.get(job_id)
        if record is None:
            raise ConsoleError("unknown job id")
        return record
