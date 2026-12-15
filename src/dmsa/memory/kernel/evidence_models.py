"""证据组合的数据模型: 候选、子问题、组、预算、选取方案与渲染校验报告.

本模块只放纯数据与校验, 不做检索也不做渲染, 供
:mod:`dmsa.memory.kernel.evidence_sets`、:mod:`dmsa.memory.kernel.evidence_render`
与上游 05 的状态核验复用。
"""

from __future__ import annotations

from dataclasses import dataclass

from dmsa.memory.coding.models import CodingMemoryValidationError


class EvidenceSetError(CodingMemoryValidationError):
    """证据组合的输入或参数不合法."""


def _require_text(value: object, field_name: str) -> None:
    """校验必填文本字段."""
    if not isinstance(value, str) or not value.strip():
        raise EvidenceSetError(f"{field_name} must be nonempty text")


def _require_optional_seconds(value: int | None, field_name: str) -> None:
    """校验可选的 Unix 秒时间戳."""
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise EvidenceSetError(f"{field_name} must be nonnegative Unix seconds")


@dataclass(frozen=True)
class FacetSpec:
    """查询需要回答的一个子问题面.

    facet 是子问题的稳定标识; keywords 用于把候选正文确定性地落到子问题上;
    weight 表达该子问题的重要程度; required=False 表示只在有余量时补充。
    """

    facet: str
    keywords: tuple[str, ...] = ()
    weight: float = 1.0
    required: bool = True
    label: str = ""

    def __post_init__(self) -> None:
        """校验子问题标识、关键词与权重."""
        _require_text(self.facet, "facet")
        for keyword in self.keywords:
            _require_text(keyword, "keyword")
        if isinstance(self.weight, bool) or not isinstance(self.weight, (int, float)):
            raise EvidenceSetError("weight must be a number")
        if self.weight <= 0:
            raise EvidenceSetError("weight must be positive")

    @property
    def display(self) -> str:
        """标注用名称: 有中文标签用标签, 否则用子问题 ID."""
        return self.label or self.facet


@dataclass(frozen=True)
class EvidenceCandidate:
    """一条参与组合选择的证据候选.

    id 是候选的稳定标识; text 是原文正文; facets 与 requires 可由上游显式给出,
    未给出时由正文关键词与明确引用推导; guards 与 required_spans 是裁剪后必须
    仍然可见的原句; revision 与 valid_from/valid_to 描述版本与生效期(左闭右开);
    visible 与 active 分别对应上游的可见性与有效性核验结果。
    """

    id: str
    text: str
    source: str = ""
    score: float = 0.0
    facets: frozenset[str] = frozenset()
    requires: frozenset[str] = frozenset()
    guards: tuple[str, ...] = ()
    required_spans: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    revision: str = ""
    valid_from: int | None = None
    valid_to: int | None = None
    date: str = ""
    span: tuple[int, int] | None = None
    visible: bool = True
    active: bool = True

    def __post_init__(self) -> None:
        """校验候选标识、正文、时间区间与字符区间."""
        _require_text(self.id, "id")
        _require_text(self.text, "text")
        for guard in self.guards:
            _require_text(guard, "guard")
        for required in self.required_spans:
            _require_text(required, "required span")
        for alias in self.aliases:
            _require_text(alias, "alias")
        _require_optional_seconds(self.valid_from, "valid_from")
        _require_optional_seconds(self.valid_to, "valid_to")
        if (
            self.valid_from is not None
            and self.valid_to is not None
            and self.valid_from >= self.valid_to
        ):
            raise EvidenceSetError("valid_from must be earlier than valid_to")
        if self.span is not None:
            start, end = self.span
            if start < 0 or end < start:
                raise EvidenceSetError("span must be a half-open range with start <= end")


@dataclass(frozen=True)
class EvidenceBudget:
    """交付文本的字符、token 与条数上限."""

    char_budget: int = 120_000
    token_budget: int = 32_000
    max_items: int = 100

    def __post_init__(self) -> None:
        """校验预算上限均为正整数."""
        for value, name in (
            (self.char_budget, "char_budget"),
            (self.token_budget, "token_budget"),
            (self.max_items, "max_items"),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise EvidenceSetError(f"{name} must be a positive integer")


@dataclass(frozen=True)
class EvidenceGroup:
    """一组证据: 成员、覆盖的子问题、自洽性与计费."""

    key: str
    members: tuple[str, ...]
    facets: frozenset[str]
    complete: bool
    reason: str
    cost_chars: int = 0
    cost_tokens: int = 0
    relevance: float = 0.0


@dataclass(frozen=True)
class Exclusion:
    """一条没有进入交付的候选及原因."""

    candidate_id: str
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class DegradedMember:
    """以有边界的形式交付的成员及其缺失前提."""

    candidate_id: str
    group_key: str
    missing: tuple[str, ...]
    note: str


@dataclass(frozen=True)
class SelectionPlan:
    """一次证据组合选择的完整结果."""

    groups: tuple[EvidenceGroup, ...]
    order: tuple[str, ...]
    rendered: str
    covered_facets: frozenset[str]
    missing_facets: frozenset[str]
    missing_labels: tuple[str, ...]
    total_chars: int
    total_tokens: int
    exclusions: tuple[Exclusion, ...]
    degraded: tuple[DegradedMember, ...]
    delivered: tuple[EvidenceCandidate, ...]
    annotation: str = ""
    diagnostics: tuple[str, ...] = ()
    requires: tuple[tuple[str, tuple[str, ...]], ...] = ()
    facet_labels: tuple[tuple[str, str], ...] = ()

    @property
    def selected_ids(self) -> tuple[str, ...]:
        """交付顺序中的候选 ID."""
        return self.order

    @property
    def complete(self) -> bool:
        """是否覆盖了全部必需的子问题."""
        return not self.missing_facets

    def group_of(self, candidate_id: str) -> EvidenceGroup | None:
        """返回候选所属的组; 不在交付内时返回 None."""
        for group in self.groups:
            if candidate_id in group.members:
                return group
        return None


@dataclass(frozen=True)
class MemberCheck:
    """单条候选在最终正文里的可见性核对结果."""

    candidate_id: str
    visible: bool
    missing_spans: tuple[str, ...]
    missing_guards: tuple[str, ...]
    missing_note: bool


@dataclass(frozen=True)
class RenderReport:
    """最终正文的完整性核对结果."""

    ok: bool
    members: tuple[MemberCheck, ...]
    complete_groups: tuple[str, ...]
    broken_groups: tuple[str, ...]
    reasons: tuple[str, ...]

    def broken_member_ids(self) -> tuple[str, ...]:
        """返回被判定为残缺的候选 ID."""
        return tuple(
            member.candidate_id
            for member in self.members
            if member.missing_spans or member.missing_guards or member.missing_note
        )
