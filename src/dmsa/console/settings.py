"""控制台运行配置与能力开关。

能力开关默认全部关闭：写操作、后台任务与模型调用都需要显式开启，
避免一个只读浏览入口意外变成可写或可发起付费调用的入口。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from dmsa.errors import ConsoleError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


@dataclass(frozen=True)
class ConsoleSettings:
    """控制台启动参数、路径根与三级能力开关。"""

    database: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    token: str = ""
    allow_writes: bool = False
    allow_jobs: bool = False
    allow_models: bool = False
    repo_root: Path = field(default_factory=Path.cwd)
    dataset_roots: tuple[Path, ...] = ()

    def __post_init__(self) -> None:
        """把路径规范化为绝对路径并校验端口范围。"""
        object.__setattr__(self, "database", Path(self.database).expanduser().resolve())
        object.__setattr__(self, "repo_root", Path(self.repo_root).expanduser().resolve())
        roots: list[Path] = []
        for root in self.dataset_roots:
            resolved = Path(root).expanduser().resolve()
            if not resolved.is_dir():
                raise ConsoleError(f"dataset root not found: {resolved}")
            roots.append(resolved)
        object.__setattr__(self, "dataset_roots", tuple(roots))
        if not 1 <= self.port <= 65535:
            raise ConsoleError("port must be between 1 and 65535")
        if not self.database.is_file():
            raise ConsoleError(f"DMSA database not found: {self.database}")

    def allowed_dataset_roots(self) -> list[Path]:
        """返回允许作为评测输入的根目录：仓库根 + 显式配置的数据集根。"""
        return [self.repo_root, *self.dataset_roots]

    @property
    def results_root(self) -> Path:
        """评测结果产物目录。"""
        return self.repo_root / "benchmarks" / "results"

    @property
    def datasets_root(self) -> Path:
        """外部数据集根目录。"""
        return self.repo_root / "datasets"

    @property
    def vertical_root(self) -> Path:
        """垂直领域评测数据根目录。"""
        return self.repo_root / "data" / "vertical-eval"

    @property
    def manifests_root(self) -> Path:
        """控制台可写清单目录（与 benchmarks/coding/fixtures 分离）。"""
        return self.repo_root / "benchmarks" / "coding" / "manifests"

    @property
    def jobs_root(self) -> Path:
        """后台任务日志目录。"""
        return self.results_root / ".console-jobs"

    def capabilities(self) -> dict[str, bool]:
        """返回当前能力开关快照，供前端决定是否渲染写操作入口。"""
        return {
            "writes": self.allow_writes,
            "jobs": self.allow_jobs,
            "models": self.allow_models,
            "token_required": bool(self.token),
        }
