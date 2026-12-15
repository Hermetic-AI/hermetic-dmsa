"""提案校验 (05E 影子实验的纯逻辑): 模型只提名依赖组, 程序决定可用性.

输入 (``model_input``) 只有一个结论、若干候选前提与若干原件 (规则、特批); 输出只允许
``conclusion_id``、``groups``、``same_root_pairs``、``evidence_ids`` 四个字段。校验不看
提案里的理由, 只按程序自己的规则核对:

- **时序**: ``submitted_revision`` 不等于 ``current_revision`` 的迟到回包丢弃, 不污染新版本;
- **范围**: 编号必须出自输入的白名单 (结论、前提、原件), 越权编号一律拒绝;
- **来源根**: 同根的对 (转述与原件) 声明之后并成一个根。两个支持组并根后相同, 或者
  只差一个前提而这两条文字相互包含 (没声明的转述), 都不是两条独立依据;
- **明确依赖**: 每个支持组要有一份自己的原件; 原件少于支持组时, 缺的那份不能靠猜补齐。

通过核对只得到「仅限影子记录」(shadow_only), 不写正式依赖。模型不得撤销、恢复或写
正式边。本模块不碰数据库、不建客户端; 适配器与影子回放在别处。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

from dmsa.memory.kernel.support_nodes import SupportError, require_scope

SHADOW_ONLY = "shadow_only"
REJECT = "reject"
DISCARD = "discard"
PROPOSAL_FIELDS = ("conclusion_id", "groups", "same_root_pairs", "evidence_ids")
# 输出协议版本: 字段集合或判定规则一变就换版本, 任务键与影子记录都带着它。
PROTOCOL_VERSION = "support-proposal/1"

# 一个支持组最多几个前提、一次提案最多几个支持组: 超出说明把整段对话当成了理由。
MAX_GROUP_WIDTH = 4
MAX_GROUPS = 8


@dataclass(frozen=True)
class Item:
    """输入里的一个编号与它的文字."""

    id: str
    text: str


@dataclass(frozen=True)
class ProposalInput:
    """只有编号与文字的候选输入; 原件是规则与特批等必须预先给出的依据."""

    conclusion: Item
    premises: tuple[Item, ...]
    sources: tuple[Item, ...]

    @property
    def ids(self) -> dict[str, str]:
        """编号 → 文字 (三类合在一起, 编号在输入内必须唯一)."""
        return {item.id: item.text for item in (self.conclusion, *self.premises, *self.sources)}


@dataclass(frozen=True)
class Proposal:
    """解析后的提案: 结论编号、若干组前提、同根的对、引用的原件."""

    conclusion_id: str
    groups: tuple[tuple[str, ...], ...]
    same_root_pairs: tuple[tuple[str, str], ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Verdict:
    """一次核对的结论: 仅限影子记录 / 拒绝 / 丢弃, 附原因与调用耗时."""

    action: str
    reason: str
    call_ms: float = 0.0


def _items(value: object, field: str) -> tuple[Item, ...]:
    """解析一类候选 (编号与文字都是非空字符串, 编号不重复)."""
    if not isinstance(value, list) or not value or len(value) > 64:
        raise SupportError(f"{field} must be a nonempty list")
    found: list[Item] = []
    for entry in value:
        if not isinstance(entry, Mapping) or set(entry) != {"id", "text"}:
            raise SupportError(f"{field} entries must have exactly id and text")
        ident, text = entry["id"], entry["text"]
        if not isinstance(ident, str) or not ident.strip():
            raise SupportError(f"{field} id must be nonempty text")
        if not isinstance(text, str) or not text.strip():
            raise SupportError(f"{field} text must be nonempty text")
        found.append(Item(ident, text))
    if len({item.id for item in found}) != len(found):
        raise SupportError(f"{field} ids must be unique")
    return tuple(found)


def parse_input(model_input: Mapping[str, object]) -> ProposalInput:
    """解析候选输入; 多余字段、缺字段、类型不对都拒绝 (输入也按数据处理)."""
    if not isinstance(model_input, Mapping) or set(model_input) != {
        "conclusion",
        "premises",
        "sources",
    }:
        raise SupportError("model_input must have exactly conclusion, premises and sources")
    conclusion = _items([model_input["conclusion"]], "conclusion")
    proposal = ProposalInput(
        conclusion[0],
        _items(model_input["premises"], "premises"),
        _items(model_input["sources"], "sources"),
    )
    if len(proposal.ids) != 1 + len(proposal.premises) + len(proposal.sources):
        raise SupportError("ids must be unique across conclusion, premises and sources")
    return proposal


def _text_list(value: object, field: str, pair: bool = False) -> tuple[tuple[str, ...], ...]:
    """解析「字符串列表的列表」; 每一项必须是非空字符串, 长度 1 (或成对时为 2)."""
    if not isinstance(value, list) or len(value) > 64:
        raise SupportError(f"{field} must be a list")
    found: list[tuple[str, ...]] = []
    shape = "pairs" if pair else "nonempty lists"
    for entry in value:
        sized = len(entry) == 2 if pair else 1 <= len(entry) <= MAX_GROUP_WIDTH
        ok = isinstance(entry, list) and sized
        if not ok or not all(isinstance(item, str) and item.strip() for item in entry):
            raise SupportError(f"{field} entries must be {shape} of ids")
        if pair and entry[0] == entry[1]:
            raise SupportError(f"{field} must not pair an id with itself")
        found.append(tuple(entry))
    return tuple(found)


def parse_proposal(payload: object) -> Proposal:
    """解析模型回包: 必须是只含四个字段的对象, 类型逐项核对, 不接受多余字段."""
    if not isinstance(payload, Mapping):
        raise SupportError("proposal must be an object")
    if set(payload) != set(PROPOSAL_FIELDS):
        raise SupportError("proposal must have exactly " + ", ".join(PROPOSAL_FIELDS))
    conclusion = payload["conclusion_id"]
    evidence = payload["evidence_ids"]
    if not isinstance(conclusion, str) or not conclusion.strip():
        raise SupportError("conclusion_id must be nonempty text")
    if not isinstance(evidence, list) or not all(
        isinstance(item, str) and item.strip() for item in evidence
    ):
        raise SupportError("evidence_ids must be a list of ids")
    groups = _text_list(payload["groups"], "groups")
    listed = _text_list(payload["same_root_pairs"], "same_root_pairs", pair=True)
    pairs = tuple((entry[0], entry[1]) for entry in listed)
    if not groups or len(groups) > MAX_GROUPS:
        raise SupportError(f"groups must hold 1 to {MAX_GROUPS} entries")
    if any(len(set(group)) != len(group) for group in groups):
        raise SupportError("a group must not repeat a premise")
    return Proposal(conclusion, groups, pairs, tuple(evidence))


def _fold(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip("。.!！")


def _restatement(left: str, right: str) -> bool:
    """两条文字是否像转述关系: 去掉空白与句末标点后相同, 或一方包含另一方."""
    first, second = _fold(left), _fold(right)
    return bool(first) and bool(second) and (first in second or second in first)


def _roots(group: tuple[str, ...], pairs: Mapping[str, str]) -> frozenset[str]:
    """把组里的成员换成它声明的根."""
    return frozenset(pairs.get(member, member) for member in group)


def _problem(source: ProposalInput, proposal: Proposal) -> str:
    """按范围、来源根与明确依赖核对; 没有问题返回空串."""
    known = source.ids
    if proposal.conclusion_id != source.conclusion.id:
        return "conclusion_id must name the input conclusion"
    premises = {item.id for item in source.premises}
    used = {member for group in proposal.groups for member in group}
    paired = {member for pair in proposal.same_root_pairs for member in pair}
    if not used <= premises or not paired <= premises:
        return "groups and same_root_pairs must name input premises"
    if not set(proposal.evidence_ids) <= {item.id for item in source.sources}:
        return "evidence_ids must name input sources"
    pairs: dict[str, str] = {}
    for left, right in proposal.same_root_pairs:
        if left in pairs or right in pairs:
            return "a premise can belong to at most one same_root_pair"
        # 文字更短、被另一方包含的是原件; 分不出时以第一个为原件。
        root, restated = sorted((left, right), key=lambda ident: len(known[ident]))
        pairs[restated] = root
    groups = proposal.groups
    for index, group in enumerate(groups):
        for other in groups[index + 1 :]:
            if _roots(group, pairs) == _roots(other, pairs):
                return "two groups share every root"
            alone = set(group) ^ set(other)
            if len(alone) == 2 and _restatement(*(known[ident] for ident in alone)):
                return "a restatement is not a second independent basis"
    if len(set(proposal.evidence_ids)) < len(groups):
        return "every group needs its own evidence source"
    return ""


def validate(
    source: ProposalInput, payload: object, *, submitted_revision: int, current_revision: int
) -> Verdict:
    """核对一份回包: 迟到的丢弃, 其余按规则给出仅限影子记录或拒绝."""
    if submitted_revision != current_revision:
        return Verdict(DISCARD, f"submitted at {submitted_revision}, now at {current_revision}")
    try:
        proposal = parse_proposal(payload)
        problem = _problem(source, proposal)
    except SupportError as exc:
        return Verdict(REJECT, str(exc))
    return Verdict(REJECT, problem) if problem else Verdict(SHADOW_ONLY, "checked")


def task_key(
    scope: str,
    revision: int,
    source: ProposalInput,
    *,
    model: str,
    prompt_version: str,
    day: str,
) -> str:
    """任务的去重键: 作用域、版本、有效日、规范化输入、模型指纹与协议版本一起绑定.

    任何一项变了就是新任务; 都没变就是同一个任务, 迟到或重复的回包不必再算。
    """
    require_scope(scope)
    digest = hashlib.sha256(
        json.dumps(
            [scope, revision, day, model, prompt_version, PROTOCOL_VERSION, source.ids],
            ensure_ascii=False,
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return digest[:32]


__all__ = [
    "DISCARD",
    "MAX_GROUPS",
    "MAX_GROUP_WIDTH",
    "PROPOSAL_FIELDS",
    "PROTOCOL_VERSION",
    "REJECT",
    "SHADOW_ONLY",
    "Item",
    "Proposal",
    "ProposalInput",
    "Verdict",
    "parse_input",
    "parse_proposal",
    "task_key",
    "validate",
]
