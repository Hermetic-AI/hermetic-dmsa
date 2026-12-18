"""复查与组合共享的单项证据判定。"""

from collections.abc import Mapping, Sequence

from dmsa.memory.kernel.evidence_models import FacetSpec
from dmsa.memory.kernel.evidence_text import aligned, facet_hits
from dmsa.memory.kernel.relevance_intent import scoped_match
from dmsa.memory.kernel.search_trace import mark
from dmsa.memory.kernel.support_spec_lexicon import QueryComponent, context_hint, related_terms
from dmsa.memory.kernel.verbatim_intent import clean_query


def relevant(
    row: Mapping[str, object],
    query: str,
    facets: frozenset[str],
    specs: Sequence[FacetSpec],
    cid: str = "",
) -> bool:
    """完整答案之外，接受明确的上下文。仅同主题不足以回答有类型的问题。"""
    if not specs or row.get("diagnostic_only") or row.get("revocation_notice"):
        return True
    text = str(row["text"])
    if (decision := scoped_match(query, text, evidence=True)) is not None:
        mark("scope", [cid], "match" if decision else "reject")
        return decision
    mark("scope", [cid], "undetermined")
    query = clean_query(query)
    if facets:
        return True
    if not any(isinstance(s, QueryComponent) for s in specs):
        if related_terms(text, query):
            return True
        mark("relevance", [cid], "miss")
        return False
    if context_hint(text, query):
        return True
    context = str(row.get("verified_context", ""))
    matched = bool(
        context
        and aligned(query, context)
        and facet_hits(context, [s for s in specs if isinstance(s, QueryComponent)])
    )
    if not matched:
        mark("relevance", [cid], "miss")
    return matched
