"""单机串行实验队列，系统并发由固定异步工作进程处理。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dmsa.config import config_path
from dmsa.console.comparison.experiments import finish
from dmsa.console.comparison.health import STAGES, Checks
from dmsa.console.comparison.store import Json, Store, encode
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleJobError

COMMAND = (sys.executable, "-m", "benchmarks.comparison")


class Runner:
    """工作进程不接收用户提供的 argv，也不转发标准错误。"""

    def __init__(self, settings: ConsoleSettings) -> None:
        """恢复上次中断的检查点，不自动重放外部调用。"""
        self.store = Store(settings.jobs_root)
        self.checks = Checks(self.store, settings.allow_models, settings.allow_jobs)
        self.cwd = Path(__file__).resolve().parents[4]
        if not (self.cwd / "benchmarks/comparison/__main__.py").is_file():
            self.cwd = settings.repo_root
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="comparison")
        if settings.allow_jobs and self.store.path.is_file():
            with self.store.open() as db:
                active = db.execute(
                    "SELECT id FROM experiments WHERE status IN ('queued','running')"
                ).fetchall()
            for row in active:
                finish(self.store, row[0], interrupted=True)

    def submit(self, exp: str) -> None:
        """任务异步提交，避免依赖 HTTP 请求的事件循环。"""
        self.executor.submit(self._run, exp)

    def _environment(self) -> dict[str, str]:
        """子进程切换目录时继续读取启动控制台所用的本机配置。"""
        path = config_path()
        return {**os.environ, "DMSA_CONFIG_FILE": str(path)} if path else dict(os.environ)

    def _run(self, exp: str) -> None:
        try:
            subprocess.run(
                [*COMMAND, str(self.store.root), exp],
                cwd=self.cwd,
                env=self._environment(),
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
        except (subprocess.SubprocessError, OSError):
            finish(self.store, exp, interrupted=True)

    def inspect(self, items: list[Json]) -> Json:
        """仅调用固定的轻量检查入口，失败不改写完整测试结论。"""
        try:
            process = subprocess.run(
                [*COMMAND, "health"],
                cwd=self.cwd,
                env=self._environment(),
                shell=False,
                input=encode(items).encode(),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=15 + 5 * len(items),
                check=True,
            )
            result: Json = json.loads(process.stdout)
            return result
        except (subprocess.SubprocessError, ValueError, OSError):
            return {}

    def probe(self, config: Json) -> Json:
        """用单独的临时目录传回当前阶段，不暴露输入和原始响应。"""
        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder) / "stage"
            done = threading.Event()
            job = config.get("_check_id", "")

            def watch() -> None:
                while not done.wait(0.4):
                    try:
                        value = stage.read_text(encoding="ascii")
                        if job and value in {"ingest", "search", "reset", "connect"}:
                            STAGES[job] = value
                    except OSError:
                        continue

            thread = threading.Thread(target=watch, daemon=True)
            thread.start()
            try:
                return self._probe(config, stage)
            finally:
                done.set()
                thread.join()

    def _probe(self, config: Json, stage: Path) -> Json:
        """试跑配置只走标准输入，防止命令行泄密。"""
        try:
            process = subprocess.run(
                [*COMMAND, "probe", str(stage)],
                cwd=self.cwd,
                env=self._environment(),
                shell=False,
                input=encode(config).encode(),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=90 + 3 * config["default_params"].get("timeout_sec", 30),
                check=True,
            )
            result: Json = json.loads(process.stdout)
            return result
        except (subprocess.SubprocessError, ValueError, OSError) as exc:
            raise ConsoleJobError("dry-run unavailable, check worker and credentials") from exc
