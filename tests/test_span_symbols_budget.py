"""方向 04：预算边界与 Python 历史代码符号定位的专属测试。

预算装配必须整句粒度、装不下就如实降级；同名符号用类限定消歧并保留
行段元数据。散文行为与授权降级见 tests/test_source_span.py。
"""

from dmsa.memory.kernel.source_span import SpanAnchor, digest_text, locate_span

CODE = (
    "class BaseClient:\n"
    "    def close(self):\n"
    "        return 1\n"
    "\n"
    "class ShardClient(BaseClient):\n"
    "    def close(self):\n"
    "        return 2\n"
)

FILLER = "本段与预算无关，只用来撑长原文，确保全文必然超过测试预算。"


def test_budget_edges_do_not_cut_sentences():
    """预算边界：装不下时整句降级，绝不截出反义半句。"""
    text = "一、标准\n上限为 100 元。\n试用期不适用。\n" + FILLER
    digest = digest_text(text)
    anchor = SpanAnchor(quote="上限为 100 元")
    fit = locate_span(text, source_id="m", revision=1, digest=digest,
                      anchor=anchor, max_chars=22)
    assert fit.excerpt == "上限为 100 元。\n试用期不适用。"
    assert not fit.complete
    assert fit.missing == ("一、标准",)
    tight = locate_span(text, source_id="m", revision=1, digest=digest,
                        anchor=anchor, max_chars=17)
    assert tight.excerpt == "一、标准\n上限为 100 元。"
    assert tight.missing == ("试用期不适用。",)
    exact = locate_span(text, source_id="m", revision=1, digest=digest,
                        anchor=anchor, max_chars=10)
    assert exact.excerpt == "上限为 100 元。"
    assert not exact.complete
    below = locate_span(text, source_id="m", revision=1, digest=digest,
                        anchor=anchor, max_chars=9)
    assert below.reason == "budget_insufficient"
    assert below.excerpt == ""
    assert below.candidates == ((5, 15),)  # 03 可复算的最短需要范围


def test_token_budget_uses_counter():
    """token 预算：使用调用方计数器，不按字符数。"""
    text = "一、标准\n上限为 100 元。\n试用期不适用。\n" + FILLER
    result = locate_span(
        text,
        source_id="m",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(quote="上限为 100 元"),
        token_count=lambda s: len(s) // 2,
        max_tokens=12,
    )
    assert result.excerpt == "一、标准\n上限为 100 元。\n试用期不适用。"
    assert len(result.excerpt) // 2 <= 12


def test_same_named_methods_are_ambiguous_then_resolved():
    """同名方法：裸名歧义、类名提示消歧、行段元数据与逐字还原。"""
    digest = digest_text(CODE)
    ambiguous = locate_span(
        CODE, source_id="rev-1", revision=1, digest=digest,
        anchor=SpanAnchor(symbol="close"), max_chars=400,
    )
    assert ambiguous.reason == "ambiguous"
    assert len(ambiguous.candidates) == 2
    for start, end in ambiguous.candidates:
        assert "def close" in CODE[start:end]
    resolved = locate_span(
        CODE, source_id="rev-1", revision=1, digest=digest,
        anchor=SpanAnchor(symbol="close", heading_hint="ShardClient"), max_chars=400,
    )
    assert resolved.reason == "ok"
    assert resolved.symbol == "ShardClient.close"
    assert CODE[resolved.start : resolved.end] == resolved.excerpt
    assert "return 2" in resolved.excerpt
    assert (resolved.first_line, resolved.last_line) == (6, 7)


def test_symbol_qualified_name_hits_one_definition():
    """``Class.method`` 精确限定时直接命中唯一定义。"""
    result = locate_span(
        CODE, source_id="rev-1", revision=1, digest=digest_text(CODE),
        anchor=SpanAnchor(symbol="BaseClient.close"), max_chars=400,
    )
    assert result.reason == "ok"
    assert "return 1" in result.excerpt
    assert result.first_line == 2
    assert result.last_line == 3


def test_symbol_budget_insufficient_reports_need():
    """符号定义本身超预算：不返回正文，但给出 03 可复算的最短范围。"""
    result = locate_span(
        CODE, source_id="rev-1", revision=1, digest=digest_text(CODE),
        anchor=SpanAnchor(symbol="BaseClient.close"), max_chars=20,
    )
    assert result.reason == "budget_insufficient"
    assert result.excerpt == ""
    assert result.symbol == "BaseClient.close"
    start, end = result.candidates[0]
    assert "return 1" in CODE[start:end]
