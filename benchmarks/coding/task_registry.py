"""跨轮任务登记表: 记录每道题的身份、用途与首次查看时间, 防重叠题误入盲验.

对应 ``AGENT_MEMORY_FRONTIER_PLAN_2026-12-12.md`` §2.3:「新留出集与旧开发集有
重合」. 事故根因是 8 份计划共 198 行记录按 (repo, revision, noise) 只去掉 64 行
完全重复, 5 个 humanize 开发题被新计划归入留出, 33 道留出题里至少 14 道已有
解题实验记录 —— 这些题不能再充当新策略的首次盲验. 本模块提供:

- 登记: 仓库族、仓库、题号、父版本、目标提交、问题族、近重复补丁摘要、
  用途与首次查看结果时间, JSON 落盘, 供跨实验轮次共用;
- 降级: 题目一旦被用于调参, ``demote_to_development`` 使其永久降为开发题,
  后续 ``blind_candidates`` 不再放行;
- 盲验筛选: ``blind_candidates`` 只放行「未查看过结果、未登记过、且无
  近重复补丁」的候选, 重叠题一律排除并给出排除原因;
- 重叠审计: ``check_overlap`` 对两批计划行按 (repo, task) 求交, 供轮次交接复核.

新确认集的切分原则（按仓库族与时间、先冻结唯一候选再揭晓）由调用方执行;
本模块负责让「看过结果的题」无法再次伪装成首次盲验.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError

SCHEMA_VERSION = 1

PURPOSE_DEVELOPMENT = "development"
PURPOSE_CANDIDATE = "holdout-candidate"
PURPOSE_FROZEN = "holdout-frozen"
PURPOSE_DIAGNOSTIC = "diagnostic"
PURPOSES = (PURPOSE_DEVELOPMENT, PURPOSE_CANDIDATE, PURPOSE_FROZEN, PURPOSE_DIAGNOSTIC)


class TaskRegistryError(DMSAError):
    """任务登记冲突: 身份不一致的重登记或未知条目操作."""


@dataclass(frozen=True)
class TaskRecord:
    """一道评测任务在登记表里的完整身份."""

    repo_family: str
    repo: str
    task_id: str
    parent_revision: str
    target_revision: str
    question_family: str
    patch_digest: str
    purpose: str = PURPOSE_DEVELOPMENT
    first_result_at: str | None = None
    demoted_reason: str | None = None
    notes: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        """仓库与题号构成跨轮唯一键."""
        return (self.repo, self.task_id)

    def viewed(self) -> bool:
        """结果是否已被查看过; 查看过即失去首次盲验资格."""
        return self.first_result_at is not None


class TaskRegistry:
    """JSON 落盘的跨轮任务登记表."""

    def __init__(self, path: str | Path) -> None:
        """打开登记表文件; 不存在时按空表起步."""
        self.path = Path(path)
        self._tasks: dict[tuple[str, str], TaskRecord] = {}
        if self.path.exists():
            payload = json.loads(self.path.read_text(encoding="utf8"))
            if payload.get("schema_version") != SCHEMA_VERSION:
                raise TaskRegistryError("unsupported task registry schema version")
            for raw in payload.get("tasks", []):
                record = TaskRecord(**raw)
                self._tasks[record.key] = record

    def _save(self) -> None:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "tasks": [asdict(record) for record in sorted(
                self._tasks.values(), key=lambda r: r.key
            )],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
        tmp.replace(self.path)

    def register(self, records: Iterable[TaskRecord], *, replace: bool = False) -> int:
        """登记一批任务身份, 返回新增条数; 身份冲突时拒绝而不是覆盖.

        同一 (repo, task_id) 再次登记时, 除 ``purpose``/``notes`` 外的身份字段
        (仓库族、版本、问题族、补丁摘要) 必须一致; ``replace=True`` 允许整条
        覆盖, 供修正录入错误使用.
        """
        added = 0
        for record in records:
            if record.purpose not in PURPOSES:
                raise TaskRegistryError(f"unknown purpose: {record.purpose}")
            existing = self._tasks.get(record.key)
            if existing is not None and not replace:
                identity = ("repo_family", "parent_revision", "target_revision",
                            "question_family", "patch_digest")
                if any(getattr(existing, name) != getattr(record, name) for name in identity):
                    raise TaskRegistryError(
                        f"conflicting identity for {record.repo}/{record.task_id}"
                    )
                continue
            self._tasks[record.key] = record
            added += 1
        self._save()
        return added

    def demote_to_development(self, repo: str, task_id: str, reason: str) -> TaskRecord:
        """把被调参使用过的题永久降为开发题; 不存在时拒绝."""
        record = self._tasks.get((repo, task_id))
        if record is None:
            raise TaskRegistryError(f"unknown task: {repo}/{task_id}")
        demoted = TaskRecord(
            repo_family=record.repo_family,
            repo=record.repo,
            task_id=record.task_id,
            parent_revision=record.parent_revision,
            target_revision=record.target_revision,
            question_family=record.question_family,
            patch_digest=record.patch_digest,
            purpose=PURPOSE_DEVELOPMENT,
            first_result_at=record.first_result_at,
            demoted_reason=reason,
            notes=record.notes,
        )
        self._tasks[record.key] = demoted
        self._save()
        return demoted

    def freeze_candidates(self, keys: Iterable[tuple[str, str]]) -> int:
        """把候选冻结为唯一留出组, 返回冻结条数; 已查看结果或已降级的题拒绝."""
        frozen = 0
        for repo, task_id in keys:
            record = self._tasks.get((repo, task_id))
            if record is None:
                raise TaskRegistryError(f"unknown task: {repo}/{task_id}")
            if record.viewed() or record.demoted_reason is not None:
                raise TaskRegistryError(f"task {repo}/{task_id} is not freezable")
            if record.purpose != PURPOSE_FROZEN:
                self._tasks[record.key] = TaskRecord(
                    **{**asdict(record), "purpose": PURPOSE_FROZEN}
                )
                frozen += 1
        self._save()
        return frozen

    def mark_viewed(self, repo: str, task_id: str, viewed_at: str) -> TaskRecord:
        """记录首次查看结果时间; 时间必须晚于记录过的旧值或为首次记录."""
        record = self._tasks.get((repo, task_id))
        if record is None:
            raise TaskRegistryError(f"unknown task: {repo}/{task_id}")
        if record.first_result_at is not None and viewed_at < record.first_result_at:
            raise TaskRegistryError(
                f"viewed_at {viewed_at} precedes recorded {record.first_result_at}"
            )
        updated = TaskRecord(**{**asdict(record), "first_result_at": viewed_at})
        self._tasks[record.key] = updated
        self._save()
        return updated

    def get(self, repo: str, task_id: str) -> TaskRecord | None:
        """按 (repo, task_id) 读取登记条目."""
        return self._tasks.get((repo, task_id))

    def blind_candidates(
        self, pool: Iterable[TaskRecord]
    ) -> tuple[list[TaskRecord], dict[str, list[str]]]:
        """从候选池筛出可进入首次盲验的题, 返回(通过清单, 按原因分组的排除清单).

        排除原因: ``already_registered``(同 repo+task 已登记)、``near_duplicate``(
        同仓库族且补丁摘要或版本对重复)、``already_viewed``(结果已查看)、
        ``demoted``(已被调参使用而降级).
        """
        clean: list[TaskRecord] = []
        excluded: dict[str, list[str]] = {
            "already_registered": [],
            "near_duplicate": [],
            "already_viewed": [],
            "demoted": [],
        }
        seen: set[tuple[str, str]] = set()
        for record in pool:
            label = f"{record.repo}/{record.task_id}"
            existing = self._tasks.get(record.key)
            if existing is not None:
                # 登记表里的降级/查看状态是权威记录, 优先于候选池自带字段;
                # 排除原因按最具操作性的信息优先: 降级 > 已查看 > 已登记.
                if existing.demoted_reason is not None:
                    excluded["demoted"].append(label)
                elif existing.viewed():
                    excluded["already_viewed"].append(label)
                else:
                    excluded["already_registered"].append(label)
                continue
            if record.demoted_reason is not None:
                excluded["demoted"].append(label)
                continue
            if record.viewed():
                excluded["already_viewed"].append(label)
                continue
            duplicate = any(
                prior.repo_family == record.repo_family
                and (
                    prior.patch_digest == record.patch_digest
                    or (prior.parent_revision, prior.target_revision)
                    == (record.parent_revision, record.target_revision)
                )
                for prior in self._tasks.values()
            )
            if duplicate or record.key in seen:
                excluded["near_duplicate"].append(label)
                continue
            seen.add(record.key)
            clean.append(record)
        return clean, {reason: items for reason, items in excluded.items() if items}


def check_overlap(
    previous: Iterable[Mapping[str, Any]], current: Iterable[Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """对两批计划行按 (repo, task) 求交, 返回重叠题清单供轮次交接复核."""
    old = {(str(row["repo"]), str(row["task"])) for row in previous}
    return sorted(
        {(str(row["repo"]), str(row["task"])) for row in current} & old
    )
