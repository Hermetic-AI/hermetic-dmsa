"""直接核对最终交付内容，按有效配对汇总含头成本。"""

import math
import re
from dataclasses import dataclass
from statistics import median

from cases04 import Case, check

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.ids import message_id

MID = message_id("u", "r", 0)
HEADER = re.compile(
    rf"\[request=r session=s message={MID} chars=(\d+):(\d+) role=user outcome=unknown\]"
)
ARMS = ("core_01_05", "core_04")


@dataclass
class Audit:
    """按最终命中记录证据与热查询时间。"""

    hits: list[str]
    spans: list[tuple[int, int] | None]
    retained: list[str]
    missing: list[str]
    budget_ok: bool
    complete: bool
    chars: int
    tokens: int
    hot_ns: list[int]


@dataclass
class Pair:
    """同原件、等预算的一对独立运行。"""

    case: Case
    source_hash: str
    required: dict[str, tuple[int, int]]
    chunks: list[tuple[int, int]]
    results: dict[str, Audit]

    def eligible(self) -> bool:
        """仅双侧有效、非空、完整的正常原件可比较成本。"""
        return self.case.group != "fault" and all(r.complete for r in self.results.values())


def _span(hit: str, source: str) -> tuple[int, int] | None:
    """禁止去空白或改换行，按字符下标严格核验。"""
    head, sep, body = hit.partition("\n")
    match = HEADER.fullmatch(head)
    if not match or not sep:
        return None
    a, b = map(int, match.groups())
    return (a, b) if 0 <= a < b <= len(source) and source[a:b] == body else None


def audit(case: Case, hits: list[str]) -> Audit:
    """协议固定 top_k=1，每个必要依据都要在可核实的返回范围中。"""
    rendered = "\n\n".join(hits)
    chars, tokens = len(rendered), estimate_tokens(rendered)
    budget = chars <= case.chars and tokens <= case.tokens and len(hits) <= 1
    spans = [_span(hit, case.text) for hit in hits]
    retained = [
        key
        for key, (a, b) in case.required().items()
        if any(s and s[0] <= a and b <= s[1] for s in spans)
    ]
    missing = [key for key in case.needs if key not in retained]
    complete = not case.fault and budget and bool(hits) and None not in spans and not missing
    return Audit(hits, spans, retained, missing, budget, complete, chars, tokens, [])


def controls(cross: Case) -> None:
    """用构造的正确包、伪坐标和截断包验证核对器。"""

    def render(a: int, b: int) -> str:
        return (
            f"[request=r session=s message={MID} chars={a}:{b} role=user outcome=unknown]\n"
            + cross.text[a:b]
        )

    hit = render(192, 400)
    valid = audit(cross, [hit])
    check(valid.complete and (valid.chars, valid.tokens) == (343, 222), "bad control")
    check(audit(cross, [render(198, 395)]).missing == ["condition", "exception"], "isolated target")
    for invalid in (
        [],
        [hit[:-1]],
        [hit.replace("192:400", "191:399")],
        [hit.replace(MID, "foreign")],
        [hit, hit],
    ):
        check(not audit(cross, invalid).complete, "invalid evidence counted")
    results = {ARMS[0]: valid, ARMS[1]: audit(cross, [])}
    check(not Pair(cross, "", {}, [], results).eligible(), "empty result counted")


def _timing(samples: list[int]) -> dict[str, float]:
    """中位数与最近秩 P95，单位毫秒。"""
    if not samples:
        return {}
    return {
        "n": len(samples),
        "median_ms": median(samples) / 1e6,
        "p95_ms": sorted(samples)[math.ceil(0.95 * len(samples)) - 1] / 1e6,
    }


def _counts(pairs: list[Pair], arm: str) -> dict[str, object]:
    """必要依据按类别逐条计数，空包记为缺失。"""
    rows = [p.results[arm] for p in pairs]
    kinds = sorted({key for p in pairs for key in p.required})
    return {
        "complete": sum(r.complete for r in rows),
        "empty": sum(not r.hits for r in rows),
        "hits": sum(len(r.hits) for r in rows),
        "exact": sum(s is not None for r in rows for s in r.spans),
        "over_budget": sum(not r.budget_ok for r in rows),
        "retained": sum(len(r.retained) for r in rows),
        "needs": sum(len(p.required) for p in pairs),
        "by_kind": {
            key: [sum(key in r.retained for r in rows), sum(key in p.required for p in pairs)]
            for key in kinds
        },
        "incomplete": [p.case.name for p in pairs if not p.results[arm].complete],
        "hot": _timing([ns for r in rows for ns in r.hot_ns]),
    }


def summary(pairs: list[Pair]) -> dict[str, object]:
    """保留配对胜负、排除记录与合计字符，避免把缺答当作节省。"""
    valid = [p for p in pairs if p.eligible()]
    baseline, changed = ARMS

    def cost(unit: str) -> dict[str, object]:
        values = [sum(int(getattr(p.results[arm], unit)) for p in valid) for arm in ARMS]
        return {
            baseline: values[0],
            changed: values[1],
            "saving": 1 - values[1] / values[0] if values[0] else None,
        }

    return {
        "pairs": len(pairs),
        **{arm: _counts(pairs, arm) for arm in ARMS},
        "wins": [
            p.case.name
            for p in pairs
            if p.results[changed].complete and not p.results[baseline].complete
        ],
        "losses": [
            p.case.name
            for p in pairs
            if p.results[baseline].complete and not p.results[changed].complete
        ],
        "eligible": len(valid),
        "excluded": [p.case.name for p in pairs if not p.eligible()],
        "chars": cost("chars"),
        "tokens": cost("tokens"),
        "larger": [
            p.case.name for p in valid if p.results[baseline].chars < p.results[changed].chars
        ],
    }


def summarize(pairs: list[Pair]) -> dict[str, object]:
    """按来源、长度及检索条件分层，损坏实验独立计数。"""
    normal = [p for p in pairs if p.case.group == "normal"]
    fault = [p for p in pairs if p.case.fault]
    healthy = {p.case.name: p for p in pairs if not p.case.fault}
    masked = [
        p
        for p in fault
        if not healthy[p.case.name.removesuffix("_" + p.case.fault)].results[ARMS[1]].complete
    ]
    groups = {
        "diagnostic": [p for p in pairs if p.case.group == "diagnostic"],
        "normal": normal,
        "single_short": [p for p in normal if len(p.chunks) == 1 and len(p.case.text) <= 600],
        "single_long": [p for p in normal if len(p.chunks) == 1 and len(p.case.text) > 600],
        "multi": [p for p in normal if len(p.chunks) > 1],
        "long": [p for p in normal if len(p.case.text) > 600],
        "edge": [p for p in pairs if p.case.group == "edge"],
        "budget": [p for p in pairs if p.case.group == "budget"],
        "all_answerable": [
            p for p in pairs if p.case.group in ("normal", "edge") or p.case.name == "cross_fit"
        ],
    }
    for tag in ("zh", "en", "m4_seen", "public_local"):
        groups[tag] = [p for p in normal if tag in (p.case.lang, p.case.origin)]
    return {
        **{name: summary(items) for name, items in groups.items()},
        "fault": {
            "pairs": len(fault),
            "masked_core_04": [p.case.name for p in masked],
            "core_04_complete_to_empty": sum(
                not p.results[ARMS[1]].hits for p in fault if p not in masked
            ),
            **{
                arm: {
                    "refused": sum(not p.results[arm].hits for p in fault),
                    "returned": [p.case.name for p in fault if p.results[arm].hits],
                }
                for arm in ARMS
            },
        },
    }
