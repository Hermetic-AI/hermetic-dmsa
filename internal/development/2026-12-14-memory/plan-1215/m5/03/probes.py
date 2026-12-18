"""03 的公开诊断输入与逐源核对。编号是写入顺序，不使用产品相关性判据。"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from dmsa.memory import SearchPolicy
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.models import CodingMemoryError, SearchHit
from dmsa.memory.kernel.features import FEATURE_ENV, load_policy

ARMS = ("core_01_05", "core_03")
NEED = "Business class needs the trip to be approved."
RULE = "The employee policy allows business class for senior employees."
CANCEL = "The employee policy was cancelled last week."
TRIP = "I am travelling to Lisbon next week."
ASK = "Can I book business class for this trip?"
NOISE = "The invoice archive is due on Friday."
HEAD = "I can book business class for this trip."
CITE = f"{HEAD}\nThis is because {RULE[:-1]} and i{TRIP[1:]}"
Record = dict[str, Any]


def check(ok: bool, reason: str) -> None:
    """实验设置不一致时阻止比较。"""
    if not ok:
        raise CodingMemoryError(reason)


def digest(obj: object) -> str:
    """为受控输入与返回正文计算可复核摘要。"""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class Probe:
    """必需组和可选组按原件编号核对，组内须全有。"""

    name: str
    texts: tuple[str, ...]
    required: tuple[int, ...]
    query: str = ASK
    optional: tuple[int, ...] = ()
    noise: tuple[int, ...] = ()
    forbidden: tuple[int, ...] = ()
    top_k: int = 5
    chars: int = 120000
    tokens: int = 32000
    empty: bool = False

    def policy(self, arm: str) -> SearchPolicy:
        """仅改变 03，验证完整策略。"""
        switches = {"scope_revision", "support_state"}
        if arm == ARMS[1]:
            switches.add("evidence_sets")
        env = {var: str(int(k in switches)) for k, var in FEATURE_ENV.items()}
        policy = load_policy(SearchPolicy(max_chars=self.chars, max_tokens=self.tokens), env)
        check(
            policy
            == SearchPolicy(
                scope_revision=1,
                support_state=1,
                evidence_sets=ARMS.index(arm),
                max_chars=self.chars,
                max_tokens=self.tokens,
            ),
            "开关或额度不一致",
        )
        return policy


def cases() -> list[Probe]:
    """两侧已见输入另列。其余为自造诊断，不用于调整旧题或计算正式成绩。"""
    berlin = (NEED, "I am travelling to Berlin next week.", RULE)
    rows = [
        Probe("seen/active", berlin, (2,), optional=(1,)),
        Probe("seen/cancelled", (*berlin, CANCEL), (3,), forbidden=(2,)),
    ]
    explicit = "Can I book business class for my Lisbon trip next week?"
    target = "My Summit trip is to Lisbon next week."
    named = "Can I book business class for my Summit trip to Lisbon next week?"
    groups = [
        ("place", ASK, TRIP, "I am travelling to Kyoto next week."),
        ("destination", explicit, TRIP, "I am travelling to Kyoto next week."),
        ("pronoun", "Can I book business class for it?", TRIP, NOISE),
        ("omitted", "Can I book business class?", TRIP, NOISE),
        ("word", ASK, TRIP, "This trip takes me to Lisbon next week."),
        ("owner", named, target, "Dana's Summit trip is to Lisbon next week."),
        ("date", named, target, "My Summit trip was to Lisbon last year."),
        ("homonym", named, target, "My Summit trip is to Kyoto in December."),
        ("background", explicit, TRIP, "The Lisbon museum is closed next week."),
        ("attachment", ASK, TRIP, "The trip receipts are filed in the archive."),
    ]
    for family, query, a, b in groups:
        for index, text in enumerate((a, b)):
            good = index == 0 or family in {"place", "word"}
            rows.append(
                Probe(
                    f"{family}/{index}",
                    (NEED, text, RULE),
                    (0, 2),
                    query,
                    optional=(1,) if good else (),
                    noise=() if good else (1,),
                )
            )
    for i, others in enumerate(
        ((target, "Dana's Summit trip is to Kyoto."), ("Dana's Summit trip is to Kyoto.", target))
    ):
        rows.append(
            Probe(
                f"mixed/{i}",
                (NEED, *others, RULE, NOISE),
                (0, 3),
                named,
                optional=(1 + i,),
                noise=(2 - i, 4),
            )
        )
    rows.extend(
        [
            Probe("gap/0", (TRIP, NOISE), (), noise=(1,), empty=True),
            Probe(
                "gap/1",
                (TRIP, NOISE, "The director approved business class for this trip."),
                (2,),
                optional=(0,),
                noise=(1,),
            ),
            Probe(
                "budget/0", (NEED, TRIP, RULE, NOISE), (0, 2), optional=(1,), noise=(3,), top_k=2
            ),
            Probe(
                "budget/1", (NEED, TRIP, RULE, NOISE), (0, 2), optional=(1,), noise=(3,), top_k=4
            ),
            Probe("citation/0", (TRIP, RULE, CITE, NOISE), (0, 1, 2), noise=(3,)),
            Probe("citation/1", (TRIP, RULE, CITE, NOISE), (0, 1, 2), noise=(3,), top_k=2),
            Probe(
                "amount/0",
                ("国内住宿默认430元。", "发票周二结算。", "杭州六月住宿620元。"),
                (0, 2),
                "国内住宿默认金额和杭州六月住宿金额分别是多少？",
                noise=(1,),
                top_k=2,
            ),
            Probe(
                "amount/1",
                ("国内住宿默认430元。", "发票周二结算。", "杭州六月住宿620元。"),
                (0, 2),
                "国内住宿默认金额和杭州六月住宿金额分别是多少？",
                noise=(1,),
                top_k=3,
            ),
        ]
    )
    # 首次宽额度测得完整三原件含头和分隔 684 字、171 token，按两维分别扰动。
    for name, k, chars, tokens in [
        ("slots", 3, 120000, 32000),
        ("exact", 5, 684, 171),
        ("char_minus", 5, 683, 171),
        ("token_minus", 5, 684, 170),
    ]:
        rows.append(
            Probe(
                "edge/" + name,
                (TRIP, RULE, CITE, NOISE),
                (0, 1, 2),
                noise=(3,),
                top_k=k,
                chars=chars,
                tokens=tokens,
            )
        )
    return rows


def weigh(text: str) -> tuple[int, int]:
    """独立按字符和 UTF-8 字节复算本批中英文内容的预算。"""
    count = sum("\u4e00" <= ch <= "\u9fff" for ch in text)
    tokens = (len(text.encode()) + count + 3) // 4
    check(tokens == estimate_tokens(text), "预算口径不一致")
    return len(text), tokens


def audit(case: Probe, hits: list[SearchHit], sources: dict[str, tuple[int, str]]) -> Record:
    """按实际返回的 ID、消息、区间和原文核账，截短行单列，禁止借头部词汇命中。"""
    whole: list[int] = []
    partial: list[int] = []
    invalid: list[str] = []
    for hit in hits:
        header, _, body = hit.content.partition("\n")
        match = re.match(
            r"\[request=(\d+) session=s message=(\S+) chars=(\d+):(\d+) role=user ", header
        )
        if not match or hit.id not in sources:
            invalid.append(hit.id)
            continue
        key, mid = sources[hit.id]
        text = case.texts[key]
        if (int(match[1]), match[2], int(match[3]), int(match[4])) != (key, mid, 0, len(text)):
            invalid.append(hit.id)
        (whole if body == text else partial).append(key)
    chars, tokens = weigh("\n\n".join(h.content for h in hits))
    ok = chars <= case.chars and tokens <= case.tokens and len(hits) <= case.top_k
    visible = set(whole)
    touched = visible | set(partial)
    noise = sorted(touched.intersection(case.noise))
    stale = sorted(touched.intersection(case.forbidden))
    required = not hits if case.empty else visible.issuperset(case.required)
    orphan = any(case.texts[i].startswith(HEAD) and not required for i in touched)
    return {
        "whole": whole,
        "ids": [h.id for h in hits],
        "separate_cost": [sum(v) for v in zip(*(weigh(h.content) for h in hits), strict=True)]
        if hits
        else [0, 0],
        "within_required": required and ok and not (stale or invalid or partial or orphan),
        "partial": partial,
        "invalid": invalid,
        "chars": chars,
        "tokens": tokens,
        "budget_ok": ok,
        "required": required,
        "noise": noise,
        "stale": stale,
        "orphan": orphan,
        "optional": visible.issuperset(case.optional) if case.optional else None,
        "clean": required and ok and not (noise or stale or invalid or partial or orphan),
        "contents": [h.content for h in hits],
    }
