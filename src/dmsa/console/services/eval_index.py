"""评测结果产物索引：扫描、摘要缓存、对比与代理指标榜单。

产物形状不统一（coding / vertical / selftest / 通用），因此摘要只提取
“能安全比较”的字段：类型、运行元数据、扁平数值指标与行数。任何情况下
``official_score`` 都强制为 ``None``。

大产物（≥ :data:`dmsa.console.services.eval_sidecar.SIZE_THRESHOLD`）的摘要与
逐任务行会落到 sqlite sidecar，避免每次分页都重新解析多 MB JSON；sidecar 不可写
时静默回落到内存解析路径，接口行为保持一致。
"""

from __future__ import annotations

import json
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dmsa.console.serializers import with_official_badge
from dmsa.console.services import eval_rows, eval_sidecar
from dmsa.console.services.eval_board import build_board
from dmsa.console.services.eval_summary import higher_is_better, summarize
from dmsa.console.services.eval_types import declared_type
from dmsa.errors import ConsoleError
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.eval_index")

MAX_ARTIFACT_BYTES = 32 * 1024 * 1024
PAYLOAD_LRU = 4
_SKIP_SUFFIXES = (
    ".plan.json",
    ".checkpoint",
    ".log",
    ".md",
    ".jsonl",
    ".index.json",
    eval_sidecar.SIDECAR_SUFFIX,
)
_ARTIFACT_KEYS = ("official_score", "run_metadata", "metrics", "evaluation_type")

__all__ = [
    "MAX_ARTIFACT_BYTES",
    "PAYLOAD_LRU",
    "ResultIndex",
    "RunRef",
    "higher_is_better",
    "summarize",
]


@dataclass(frozen=True)
class RunRef:
    """一个结果文件的定位信息。"""

    run_id: str
    path: Path
    size: int
    mtime: float


class ResultIndex:
    """结果目录的扫描与缓存。"""

    def __init__(self, root: Path) -> None:
        """绑定结果目录。"""
        self._root = Path(root)
        self._summaries: dict[str, tuple[tuple[float, int], dict[str, Any] | None]] = {}
        self._payloads: OrderedDict[str, tuple[tuple[float, int], dict[str, Any]]] = OrderedDict()

    @property
    def root(self) -> Path:
        """结果目录。"""
        return self._root

    def refs(self) -> list[RunRef]:
        """扫描结果目录，返回可解析的产物引用。"""
        if not self._root.is_dir():
            return []
        refs: list[RunRef] = []
        for path in sorted(self._root.glob("*.json")):
            if path.name.startswith(".") or path.name.endswith(_SKIP_SUFFIXES):
                continue
            stat = path.stat()
            if stat.st_size > MAX_ARTIFACT_BYTES:
                _logger.warning("artifact too large to index", file=path.name, size=stat.st_size)
                continue
            refs.append(
                RunRef(
                    run_id=path.name[: -len(".json")],
                    path=path,
                    size=stat.st_size,
                    mtime=stat.st_mtime,
                )
            )
        return refs

    def runs(self) -> list[dict[str, Any]]:
        """返回全部产物摘要，按修改时间倒序。"""
        summaries: list[dict[str, Any]] = []
        for ref in self.refs():
            summary = self._summary_for(ref)
            if summary is not None:
                summaries.append(summary)
        return sorted(summaries, key=lambda item: item["modified_at"], reverse=True)

    def summary(self, run_id: str) -> dict[str, Any]:
        """返回单个产物摘要。"""
        ref = self._ref(run_id)
        summary = self._summary_for(ref)
        if summary is None:
            raise ConsoleError("artifact is not a recognizable evaluation result")
        return summary

    def load(self, run_id: str) -> dict[str, Any]:
        """返回完整产物（LRU 缓存），供详情与分页使用。"""
        ref = self._ref(run_id)
        signature = (ref.mtime, ref.size)
        cached = self._payloads.get(run_id)
        if cached is not None and cached[0] == signature:
            self._payloads.move_to_end(run_id)
            return cached[1]
        payload = self._read(ref)
        self._payloads[run_id] = (signature, payload)
        while len(self._payloads) > PAYLOAD_LRU:
            self._payloads.popitem(last=False)
        return payload

    def rows(self, run_id: str) -> tuple[Iterator[tuple[str, dict[str, Any]]], str]:
        """返回某个运行的逐任务行数据源与产物声明的评测类型。

        大产物优先读 sidecar；sidecar 缺失、过期或不可写时回落到完整产物解析。
        """
        ref = self._ref(run_id)
        sidecar = self._sidecar(ref)
        if sidecar is not None:
            return eval_sidecar.iter_rows(sidecar), eval_sidecar.read_evaluation_type(sidecar)
        payload = self.load(run_id)
        return eval_rows.iter_rows(payload), declared_type(payload)

    def compare(self, ids: list[str]) -> dict[str, Any]:
        """对比多个产物，返回相对第一个的指标差分。"""
        if len(ids) < 2:
            raise ConsoleError("compare needs at least two run ids")
        summaries = [self.summary(run_id) for run_id in ids]
        baseline = summaries[0]
        deltas: dict[str, dict[str, float]] = {}
        for other in summaries[1:]:
            for key, value in other["headline"].items():
                if key in baseline["headline"]:
                    deltas.setdefault(key, {})[other["run_id"]] = round(
                        value - baseline["headline"][key], 6
                    )
        return with_official_badge(
            {"baseline": baseline["run_id"], "runs": summaries, "deltas": deltas}
        )

    def leaderboard(self, metric: str = "", evaluation_type: str = "") -> dict[str, Any]:
        """按指标排序的代理指标榜单（永远不是官方成绩）。"""
        return with_official_badge(build_board(self.runs(), metric, evaluation_type))

    def _ref(self, run_id: str) -> RunRef:
        """按 run_id 定位产物；只接受简单文件名。"""
        if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
            raise ConsoleError("invalid run id")
        path = self._root / f"{run_id}.json"
        if not path.is_file():
            raise ConsoleError("unknown run id")
        stat = path.stat()
        return RunRef(run_id=run_id, path=path, size=stat.st_size, mtime=stat.st_mtime)

    def _summary_for(self, ref: RunRef) -> dict[str, Any] | None:
        """按 (mtime, size) 缓存摘要；非评测产物返回 None。"""
        signature = (ref.mtime, ref.size)
        cached = self._summaries.get(ref.run_id)
        if cached is not None and cached[0] == signature:
            return cached[1]
        summary = self._resolve_summary(ref)
        self._summaries[ref.run_id] = (signature, summary)
        return summary

    def _resolve_summary(self, ref: RunRef) -> dict[str, Any] | None:
        """读取摘要：sidecar 命中直接返回，否则解析产物并尝试落 sidecar。"""
        sidecar = self._sidecar(ref)
        if sidecar is not None:
            stored = eval_sidecar.read_summary(sidecar)
            if stored is not None:
                return stored
        try:
            payload = self._read(ref)
        except ConsoleError:
            return None
        if not any(key in payload for key in _ARTIFACT_KEYS):
            return None
        return summarize(ref, payload)

    def _sidecar(self, ref: RunRef) -> Path | None:
        """返回可用的 sidecar 路径：命中直接返回，过期则重建，写不进去返回 None。"""
        if not eval_sidecar.is_eligible(ref.size):
            return None
        path = eval_sidecar.sidecar_path(ref.path)
        if eval_sidecar.is_fresh(path, ref.path):
            return path
        try:
            payload = self._read(ref)
        except ConsoleError:
            return None
        if not any(key in payload for key in _ARTIFACT_KEYS):
            return None
        return eval_sidecar.build(
            ref.path,
            summarize(ref, payload),
            eval_rows.iter_rows(payload),
            declared_type(payload),
        )

    def _read(self, ref: RunRef) -> dict[str, Any]:
        """读取并解析产物。"""
        try:
            payload = json.loads(ref.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConsoleError(f"cannot parse artifact: {ref.path.name}") from exc
        if not isinstance(payload, dict):
            raise ConsoleError(f"artifact is not a JSON object: {ref.path.name}")
        return payload
