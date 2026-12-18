"""按公开评测协议组装双侧请求及独立答案。"""

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from benchmarks.memory_api.errors import MemoryApiGoldError
from benchmarks.memory_api.factors import single_factor
from benchmarks.memory_api.judge import judge_case
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, SideGold, SideSpec

ROOT = Path(__file__).resolve().parent
NAMES = (
    "revision_tail",
    "revision_middle",
    "grant_actor",
    "relay_scope",
    "withdrawal",
    "effective_day",
    "expiry_day",
    "branch_filter",
    "rate_unit",
    "reference_exception",
    "missing_fact",
    "other_owner",
)


@dataclass(frozen=True)
class Ask:
    """检索要求、答案以及人工确定的原文位置。"""

    query: str
    values: tuple[str, ...] = ()
    sources: tuple[int, ...] = ()
    limits: tuple[str, ...] = ()
    scoped: tuple[str, ...] = ()
    old: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    foreign: tuple[str, ...] = ()
    day: str = ""
    rev: int = 0

    def gold(self) -> ProbeGold:
        """从预标依据构造评分卡。"""
        return ProbeGold(
            required=tuple((v,) for v in self.values),
            optional=tuple((v,) for v in self.optional),
            limit_tokens=self.limits,
            forbidden_current=self.old,
            forbidden_scoped=self.scoped,
            forbidden_foreign=self.foreign,
            allow_empty=not self.values,
            view="historical" if self.rev else "current",
        )


@dataclass(frozen=True)
class Side:
    """一侧来源按实际写入顺序排列，位置从零开始。"""

    texts: tuple[str, ...]
    primary: Ask
    past: Ask | None = None
    outsiders: tuple[int, ...] = ()

    def build(self, uid: str) -> tuple[SideSpec, SideGold, dict[str, list[dict[str, Any]]]]:
        """生成请求、评分卡和仅用于自检的原句答卷。"""
        user = f"u-{uid}"
        adds = tuple(
            {
                "request_id": f"{uid}-r{i}",
                "user_id": "v-" + uid if i in self.outsiders else user,
                "session_id": f"{uid}-s{i}",
                "repo": "fieldbook",
                "messages": [{"role": "user", "content": t}],
            }
            for i, t in enumerate(self.texts)
        )
        searches = []
        cards = {}
        ideal: dict[str, list[dict[str, Any]]] = {}
        for key, a in (("q", self.primary), ("r", self.past)):
            if a is None:
                continue
            request: dict[str, Any] = {
                "query": a.query,
                "user_id": user,
                "repo": "fieldbook",
                "top_k": 4,
            }
            if a.day:
                request["valid_at"] = a.day
            if a.rev:
                request["known_at_revision"] = a.rev
            searches.append({"probe_id": key, "request": request})
            cards[key] = a.gold()
            ideal[key] = [{"content": self.texts[i]} for i in a.sources]
        return SideSpec(adds, tuple(searches)), SideGold(cards), ideal


@dataclass(frozen=True)
class Item:
    """题号与场景配平，附加干扰在两侧保持固定。"""

    family: int
    i: int

    @property
    def zh(self) -> bool:
        """前五题中文，后五题英文。"""
        return self.i < 5

    @property
    def noise(self) -> bool:
        """每族五对增加同主题近邻。"""
        return (self.i + self.family) % 2 == 0

    def tr(self, zh: str, en: str) -> str:
        """选择相应语言。"""
        return zh if self.zh else en

    def pick(self, *items: str) -> str:
        """逐场景轮换措辞。"""
        return items[self.i % len(items)]

    def pair(
        self, left: Side, right: Side, var: str, relation: str, distractor: str = "", bait: str = ""
    ) -> tuple[CaseSpec, CaseGold]:
        """插入近邻、平衡左右方向并用选定来源检查两侧答案。"""
        uid = f"fold{self.family + 1:02d}{self.i + 1:02d}"

        def amend(side: Side) -> Side:
            """干扰置于一切来源之前并同步回看版本。"""

            def shift(a: Ask) -> Ask:
                """平移引用。"""
                return replace(
                    a,
                    sources=tuple(k + 1 for k in a.sources),
                    rev=a.rev + 1 if a.rev else 0,
                    scoped=(*a.scoped, bait),
                )

            return Side(
                (distractor, *side.texts),
                shift(side.primary),
                shift(side.past) if side.past else None,
                tuple(k + 1 for k in side.outsiders),
            )

        if self.noise:
            left, right = amend(left), amend(right)
        if self.i in {1, 2, 5, 8, 9} and relation in {"change", "invariance"}:
            left, right = right, left
        lspec, lgold, lideal = left.build(uid)
        rspec, rgold, rideal = right.build(uid)
        spec = CaseSpec(uid, NAMES[self.family], relation, var, lspec, rspec)
        gold = CaseGold(uid, relation, lgold, rgold)
        verdict = judge_case(spec, gold, lideal, rideal)
        factor = single_factor(lspec, rspec)
        if not verdict.passed or not factor["single"] or factor["factor"] == "identical":
            raise MemoryApiGoldError(f"{uid} {factor} {verdict}")
        return spec, gold


def encode(items: list[CaseSpec | CaseGold]) -> bytes:
    """按 UTF-8、LF 编码。"""
    return "".join(
        json.dumps(asdict(t), ensure_ascii=False, separators=(",", ":")) + "\n" for t in items
    ).encode()
