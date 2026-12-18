"""控制台进程内状态：只读分析、可写记忆、RSI 协调器与后台任务。

只读分析走独立的 ``mode=ro`` 连接；写操作与检索共用一个惰性创建的
:class:`CodingMemory` 实例，并用同一把 ``RLock`` 串行化，避免同进程内
多个请求互相观察到未提交的部分写入。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import Request

from dmsa.console.comparison.runner import Runner
from dmsa.console.security import ConsoleSecurity
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.memory import CodingMemory

if TYPE_CHECKING:
    from dmsa.console.services.eval_index import ResultIndex
    from dmsa.console.services.job_runner import JobManager


class AppState:
    """控制台共享状态。"""

    def __init__(self, settings: ConsoleSettings) -> None:
        """保存设置并初始化惰性资源。"""
        self.settings = settings
        self.security = ConsoleSecurity(settings)
        self.comparison = Runner(settings)
        self.lock = threading.RLock()
        self._memory: CodingMemory | None = None
        self._rsi: IntegratedRSI | None = None
        self._jobs: JobManager | None = None
        self._results: ResultIndex | None = None

    @property
    def database(self) -> Path:
        """当前记忆库路径。"""
        return self.settings.database

    def memory(self) -> CodingMemory:
        """惰性打开可写记忆连接；同一进程共享一个实例。"""
        with self.lock:
            if self._memory is None:
                self._memory = CodingMemory(self.settings.database)
            return self._memory

    def rsi(self) -> IntegratedRSI:
        """惰性创建 RSI 协调器；模型辅助受 ``--allow-models`` 控制。"""
        with self.lock:
            if self._rsi is None:
                self._rsi = IntegratedRSI(self.memory(), models=self.settings.allow_models)
            return self._rsi

    def jobs(self) -> JobManager:
        """惰性创建后台任务管理器。"""
        with self.lock:
            if self._jobs is None:
                from dmsa.console.services.job_runner import JobManager

                self._jobs = JobManager(self.settings)
            return self._jobs

    def results(self) -> ResultIndex:
        """惰性创建评测产物索引。"""
        with self.lock:
            if self._results is None:
                from dmsa.console.services.eval_index import ResultIndex

                self._results = ResultIndex(self.settings.results_root)
            return self._results

    def close(self) -> None:
        """释放可写连接并终止后台任务；重复调用安全。"""
        with self.lock:
            self.comparison.executor.shutdown(wait=False)
            if self._jobs is not None:
                self._jobs.close()
                self._jobs = None
            if self._memory is not None:
                self._memory.close()
                self._memory = None
            self._rsi = None


def get_state(request: Request) -> AppState:
    """从 FastAPI 应用状态里取出控制台状态。"""
    state = getattr(request.app.state, "console", None)
    if not isinstance(state, AppState):
        raise ConsoleError("console state is not initialized")
    return state
