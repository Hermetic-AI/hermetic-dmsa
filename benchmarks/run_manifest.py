"""统一运行清单与逐题结果校验（方案 §5.3, coding/vertical/持续任务共用）.

方案要求「在 benchmarks 新增统一运行清单和逐题结果校验」, 并给出每个实验
至少要保存的五组字段。本模块把这份清单固化为可执行的契约:

- ``FIELD_GROUPS``: 运行/配对/证据/过程/成本五组字段名, 是落盘 completeness
  的对照表 —— 每行每个字段都必须落键（确实未测的记 ``None``）, 缺键即拒绝;
- ``RunManifest``: 一个运行的清单头（运行组字段）+ 逐题行流式登记。重复键、
  缺字段直接拒绝; 缓存命中或与既有行相同提示哈希的行如实标记为
  ``cache_hit_repeat`` —— 复制行不可当作新的独立试验;
- 汇总: 按臂/状态计数, ``independent_trials`` 只数每配对键内提示哈希首次
  出现且非缓存命中的行, 是发布判断可用的有效试验数.

清单只做记账与校验, 不解释任何指标; official_score 恒为 null 的口径由各
实验自身维护。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from benchmarks.coding.old_tests import GUARD_STATUSES
from dmsa.errors import DMSAError

# 方案 §5.3 的五组字段清单: 每行每个字段都必须落键, 未测记 None.
FIELD_GROUPS: dict[str, tuple[str, ...]] = {
    "run": (
        "run_id",
        "protocol_version",
        "code_digest",
        "dirty_tree_digest",
        "dataset_digest",
        "split_version",
    ),
    "pair": (
        "repo_family",
        "task_id",
        "revision",
        "cutoff",
        "noise",
        "seed",
        "solver_digest",
        "test_hash",
        "arm",
    ),
    "evidence": (
        "source_ids",
        "evidence_hash",
        "pre_pack_hash",
        "visible_hash",
        "prompt_hash",
        "valid_at",
        "known_at",
    ),
    "process": (
        "eligible",
        "triggered",
        "tool_action",
        "judge_version",
        "status",
        "target_exit",
        "guard_status",
        "old_exit",
    ),
    "cost": (
        "input_tokens",
        "output_tokens",
        "maintenance_tokens",
        "add_ms",
        "search_ms",
        "total_ms",
        "cache_hit",
    ),
}

# 配对键: 决定两行是否属于同一次对照试验.
PAIR_KEY = FIELD_GROUPS["pair"]

SCHEMA_VERSION = 1


class ManifestError(DMSAError):
    """运行清单违反字段契约: 缺键、重复键或头不完整."""


def _missing_fields(row: dict[str, Any]) -> list[str]:
    """返回一行里缺失的字段名（键不存在才算缺失, 值可以为 None）.

    运行组字段属于清单头（:func:`validate_header`）, 不要求逐行重复落键.
    """
    return [
        name
        for group, names in FIELD_GROUPS.items()
        if group != "run"
        for name in names
        if name not in row
    ]


def validate_header(header: dict[str, Any]) -> None:
    """校验运行清单头: 运行组六个字段必须全部落键."""
    missing = [name for name in FIELD_GROUPS["run"] if name not in header]
    if missing:
        raise ManifestError(f"run manifest header missing fields: {missing}")
    if not str(header["run_id"]).strip():
        raise ManifestError("run manifest header requires nonempty run_id")


@dataclass
class RunManifest:
    """一个实验运行的清单: 头 + 逐题行."""

    header: dict[str, Any]
    rows: list[dict[str, Any]] = field(default_factory=list)
    _seen_prompts: dict[tuple[Any, ...], str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """登记时立即校验清单头."""
        validate_header(self.header)
        for row in self.rows:
            verdict = self.add_row(row)
            row["trial_kind"] = verdict

    def add_row(self, row: dict[str, Any]) -> str:
        """登记一行逐题结果, 返回试验类型标记.

        返回 ``independent``（该配对键下提示哈希首次出现且非缓存命中）或
        ``cache_hit_repeat``（缓存命中、与既有行相同提示或逐字复制行 —— 按方案
        §5.3 一律「标明」, 不可当作新的独立试验）。缺字段时拒绝。
        """
        missing = _missing_fields(row)
        if missing:
            raise ManifestError(f"row missing fields: {missing}")
        guard = row["guard_status"]
        if guard is not None and str(guard) not in GUARD_STATUSES:
            raise ManifestError(f"unknown guard_status: {guard!r}")
        key = tuple(row[name] for name in PAIR_KEY)
        cache_hit = bool(row["cache_hit"])
        prior_prompt = self._seen_prompts.get(key)
        self._seen_prompts.setdefault(key, str(row["prompt_hash"]))
        repeat = cache_hit or (prior_prompt == str(row["prompt_hash"]))
        verdict = "cache_hit_repeat" if repeat else "independent"
        stored = dict(row)
        stored["trial_kind"] = verdict
        self.rows.append(stored)
        return verdict

    def summary(self) -> dict[str, Any]:
        """返回清单汇总: 有效试验数、缓存重复数、按臂/状态计数与旧测试保护状态分布."""
        independent = sum(1 for row in self.rows if row["trial_kind"] == "independent")
        repeats = sum(1 for row in self.rows if row["trial_kind"] == "cache_hit_repeat")
        by_arm: dict[str, int] = {}
        by_status: dict[str, int] = {}
        by_guard_status: dict[str, int] = dict.fromkeys(GUARD_STATUSES, 0)
        for row in self.rows:
            by_arm[str(row["arm"])] = by_arm.get(str(row["arm"]), 0) + 1
            by_status[str(row["status"])] = by_status.get(str(row["status"]), 0) + 1
            guard = row["guard_status"]
            by_guard_status[str(guard)] = by_guard_status.get(str(guard), 0) + 1
        return {
            "run_id": str(self.header["run_id"]),
            "n_rows": len(self.rows),
            "independent_trials": independent,
            "cache_hit_repeats": repeats,
            "by_arm": by_arm,
            "by_status": by_status,
            "by_guard_status": by_guard_status,
        }

    def field_coverage(self) -> dict[str, float]:
        """返回每组字段的非空覆盖率, 供「哪些维度没测」一目了然."""
        coverage: dict[str, float] = {}
        for group, names in FIELD_GROUPS.items():
            if group == "run":
                total = len(names)
                filled = sum(1 for name in names if self.header.get(name) is not None)
            else:
                total = len(self.rows) * len(names)
                filled = sum(
                    1
                    for row in self.rows
                    for name in names
                    if row.get(name) is not None
                )
            coverage[group] = round(filled / total, 4) if total else 0.0
        return coverage

    def to_dict(self) -> dict[str, Any]:
        """返回可持久化的清单."""
        return {
            "schema_version": SCHEMA_VERSION,
            "header": self.header,
            "rows": self.rows,
            "summary": self.summary(),
        }

    def save(self, path: str | Path) -> None:
        """原子写出清单 JSON."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf8"
        )
        tmp.replace(target)

    @classmethod
    def load(cls, path: str | Path) -> RunManifest:
        """从 JSON 载入清单并重新校验头与每一行."""
        payload = json.loads(Path(path).read_text(encoding="utf8"))
        if payload.get("schema_version") != SCHEMA_VERSION:
            raise ManifestError("unsupported run manifest schema version")
        manifest = cls(header=payload["header"])
        for row in payload.get("rows", []):
            row.pop("trial_kind", None)
            manifest.add_row(row)
        return manifest
