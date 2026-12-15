"""方向 04 原始证据定位：locate_span 的确定性单测。

覆盖精确还原、消歧、条件扩展、预算边界、代码符号、授权三态与降级；
所有断言以原始字符偏移与逐字比较为准。固定窗口对照与真实 Add 集成
样本在 tests/test_span_integration.py。
"""

import time

import pytest

from dmsa.memory.kernel.source_span import (
    SourceSpanError,
    SpanAnchor,
    digest_text,
    locate_span,
)
from dmsa.memory.kernel.span_segments import segment_text

NOTICE = (
    "关于调整差旅住宿标准的通知\n"
    "\n"
    "一、国内标准\n"
    "第一条　国内员工出差住宿上限为 500 元，自四月一日起执行。\n"
    "第三条　北京四月住宿标准为 650 元，仅四月有效。\n"
    "试用期人员不适用。\n"
    "\n"
    "二、海外标准\n"
    "第四条　海外员工住宿标准为 650 元。\n"
    "五月起不再执行本通知。\n"
)




def _domestic(**kwargs):
    kwargs.setdefault("max_chars", 110)
    return locate_span(
        NOTICE,
        source_id="msg-1",
        revision=1,
        digest=digest_text(NOTICE),
        anchor=SpanAnchor(quote="北京四月住宿标准为 650 元", heading_hint="国内"),
        **kwargs,
    )


def test_exact_location_with_verbatim_invariant():
    """定位片段必须与原文逐字一致，并带上标题与全部必要限定。"""
    result = _domestic()
    assert result.reason == "ok"
    assert result.complete
    assert NOTICE[result.start : result.end] == result.excerpt
    assert result.excerpt.endswith("试用期人员不适用。")
    assert "第三条　北京四月住宿标准为 650 元，仅四月有效。" in result.excerpt
    assert "自四月一日起执行" in result.excerpt  # 生效日期
    assert result.heading == "一、国内标准"
    assert "一、国内标准" in result.qualifiers
    assert "试用期人员不适用。" in result.qualifiers


def test_domestic_span_excludes_neighbouring_section():
    """同一通知国内、海外两个栏目：不得混入隔壁条款。"""
    result = _domestic()
    assert "海外" not in result.excerpt
    assert "900" not in result.excerpt
    assert "五月起不再执行" not in result.excerpt


def test_overseas_section_locates_own_column():
    """海外栏目的目标句带自己的标题与撤销语，不混入国内金额。"""
    result = locate_span(
        NOTICE,
        source_id="msg-1",
        revision=1,
        digest=digest_text(NOTICE),
        anchor=SpanAnchor(quote="海外员工住宿标准为 650 元", heading_hint="海外"),
        max_chars=110,
    )
    assert result.reason == "ok"
    assert NOTICE[result.start : result.end] == result.excerpt
    assert "二、海外标准" in result.excerpt
    assert "五月起不再执行" in result.excerpt
    assert "北京" not in result.excerpt
    assert "500" not in result.excerpt


def test_repeated_quote_is_ambiguous_without_hints():
    """同词多处命中且无消歧提示：如实报歧义，不任意选一个。"""
    result = locate_span(
        NOTICE,
        source_id="msg-1",
        revision=1,
        digest=digest_text(NOTICE),
        anchor=SpanAnchor(quote="650 元"),
        max_chars=110,
    )
    assert result.reason == "ambiguous"
    assert not result.complete
    assert result.excerpt == ""
    assert result.start == 0
    assert result.end == 0
    assert len(result.candidates) == 2
    for start, end in result.candidates:
        assert NOTICE[start:end] == "650 元"


def test_short_text_returns_full_document():
    """全文在预算内时直接返回全文，不造多余窗口。"""
    result = _domestic(max_chars=len(NOTICE))
    assert (result.start, result.end) == (0, len(NOTICE))
    assert result.excerpt == NOTICE
    assert result.complete
    assert result.reason == "ok"


def test_crlf_emoji_and_mixed_language_offsets():
    """CRLF、emoji 与中英混排：按 Python 字符计数，不按字节或行号。"""
    text = (
        "Policy for 2026\r\n"
        "全球标准 Global 🌍 policy: reimbursement cap is 100 USD/day。\r\n"
        "实习生 Intern 🧪 不适用该上限。\r\n"
    )
    result = locate_span(
        text,
        source_id="m",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(quote="reimbursement cap is 100 USD/day"),
        max_chars=95,
    )
    assert result.reason == "ok"
    assert result.complete
    assert text[result.start : result.end] == result.excerpt
    assert "不适用该上限" in result.excerpt  # 否定词保留
    assert "Policy for 2026" in result.excerpt  # 文档标题随条件扩展带入
    assert len("🌍") == 1  # emoji 是单个码点


def test_emoji_before_quote_keeps_char_offsets():
    """emoji 在引文之前时偏移仍按码点推进。"""
    text = "🌍🌍上限为 100 元。试用期不适用。"
    result = locate_span(
        text,
        source_id="m",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(quote="上限为 100 元"),
        max_chars=12,
    )
    assert text.find("上限为 100 元") == 2  # 引文从第 2 个码点开始
    assert result.excerpt == "🌍🌍上限为 100 元。"  # 目标句含 emoji 前缀
    assert text[result.start : result.end] == result.excerpt


def test_quote_at_document_boundaries():
    """区间起止边界：目标句位于首尾时偏移不越界。"""
    text = "试用期不适用。上限为 100 元。"
    result = locate_span(
        text,
        source_id="m",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(quote="上限为 100 元"),
        max_chars=12,
    )
    assert result.excerpt == "上限为 100 元。"
    assert result.end == len(text)
    assert text[result.start : result.end] == result.excerpt


def test_qualifier_hint_resolves_and_is_included():
    """调用方点名的限定句提示：消歧并把该句纳入片段。"""
    text = (
        "一、甲地区\n"
        "补贴标准为 100 元。\n"
        "二、乙地区\n"
        "补贴标准为 100 元。\n"
        "该标准仅限四月。\n"
    )
    base = SpanAnchor(quote="补贴标准为 100 元")
    plain = locate_span(
        text, source_id="m", revision=1, digest=digest_text(text),
        anchor=base, max_chars=30,
    )
    assert plain.reason == "ambiguous"
    hinted = locate_span(
        text, source_id="m", revision=1, digest=digest_text(text),
        anchor=SpanAnchor(quote="补贴标准为 100 元", qualifiers=("该标准仅限四月",)),
        max_chars=30,
    )
    assert hinted.reason == "ok"
    assert "该标准仅限四月。" in hinted.excerpt


def test_missing_anchor_reports_without_fabrication():
    """锚点缺失与失效：不虚构位置，不返回正文。"""
    ok_digest = digest_text(NOTICE)
    missing = locate_span(
        NOTICE, source_id="m", revision=1, digest=ok_digest,
        anchor=SpanAnchor(quote="这句话不在原文里"), max_chars=50,
    )
    assert missing.reason == "anchor_missing"
    assert missing.excerpt == ""
    stale = locate_span(
        NOTICE, source_id="m", revision=1, digest=ok_digest,
        anchor=SpanAnchor(symbol="close"), max_chars=50,
    )
    assert stale.reason == "anchor_missing"
    assert stale.excerpt == ""


def test_empty_and_whitespace_text_is_unknown_source():
    """原始文本为空：按未知来源处理，不给任何线索。"""
    for text in ("", "   \n\t"):
        result = locate_span(
            text, source_id="m", revision=1, digest=digest_text(text),
            anchor=SpanAnchor(quote="x"), max_chars=50,
        )
        assert result.reason == "source_missing"
        assert result.excerpt == ""


def test_digest_mismatch_refuses_old_spans():
    """原文已变化：摘要不符时不套旧位置，正文与候选都不返回。"""
    result = locate_span(
        NOTICE, source_id="m", revision=1, digest="0" * 64,
        anchor=SpanAnchor(quote="650 元"), max_chars=50,
    )
    assert result.reason == "digest_mismatch"
    assert result.excerpt == ""
    assert result.candidates == ()
    assert not result.qualifiers


def test_unauthorized_revoked_and_future_versions_differ():
    """不可见、已撤销、超出 known_rev 的未来版本三者要分清且都不泄露。"""
    common = {"source_id": "m", "revision": 3, "digest": digest_text(NOTICE),
                  "anchor": SpanAnchor(quote="650 元"), "max_chars": 50}
    invisible = locate_span(NOTICE, visible=False, **common)
    revoked = locate_span(NOTICE, revoked=True, **common)
    future = locate_span(NOTICE, known_rev=2, **common)
    assert invisible.reason == "unauthorized"
    assert revoked.reason == "revoked"
    assert future.reason == "unauthorized"
    for result in (invisible, revoked, future):
        assert result.excerpt == ""
        assert result.candidates == ()
        assert result.qualifiers == ()
        assert result.heading == ""



@pytest.mark.parametrize(
    "kwargs",
    [
        {"text": NOTICE, "source_id": "", "revision": 1, "digest": "d" * 64,
             "anchor": SpanAnchor(quote="650 元"), "max_chars": 10},
        {"text": NOTICE, "source_id": "m", "revision": True, "digest": "d" * 64,
             "anchor": SpanAnchor(quote="650 元"), "max_chars": 10},
        {"text": NOTICE, "source_id": "m", "revision": 1, "digest": "",
             "anchor": SpanAnchor(quote="650 元"), "max_chars": 10},
        {"text": NOTICE, "source_id": "m", "revision": 1, "digest": "d" * 64,
             "anchor": SpanAnchor(), "max_chars": 10},
        {"text": NOTICE, "source_id": "m", "revision": 1, "digest": "d" * 64,
             "anchor": SpanAnchor(quote="650 元")},
        {"text": NOTICE, "source_id": "m", "revision": 1, "digest": "d" * 64,
             "anchor": SpanAnchor(quote="650 元"), "max_chars": 0},
        {"text": NOTICE, "source_id": "m", "revision": 1, "digest": "d" * 64,
             "anchor": SpanAnchor(quote="650 元"), "max_tokens": 10},
    ],
)
def test_invalid_parameters_raise(kwargs):
    """参数非法抛 SourceSpanError，而不是静默降级。"""
    with pytest.raises(SourceSpanError):
        locate_span(**kwargs)


def test_large_text_performance():
    """超长文本（约 25 万字符）定位在常数级预算下应在秒级完成。"""
    text = "唯一目标句出现一次 here。\n" + NOTICE * 1500
    started = time.perf_counter()
    result = locate_span(
        text,
        source_id="m",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(quote="唯一目标句出现一次 here"),
        max_chars=100,
    )
    elapsed = time.perf_counter() - started
    assert result.reason == "ok"
    assert "唯一目标句出现一次 here。" in result.excerpt
    assert elapsed < 2.0, f"locate_span took {elapsed:.2f}s"


ENGLISH_NOTICE = (
    "The travel desk is open from Monday to Friday. "
    "Bookings must carry a project code. "
    "The domestic travel hotel limit is 500 yuan. "
    "Invoices are settled at the end of the following month. "
)


def test_english_sentences_are_segmented():
    """英文多句必须按句切开（此前整段成一句, 定位锚点恒空）。"""
    segments = segment_text(ENGLISH_NOTICE)
    sentences = [item for item in segments if item.kind == "sentence"]
    assert len(sentences) == 4
    assert sentences[0].text == "The travel desk is open from Monday to Friday."
    assert "hotel limit is 500 yuan." in sentences[2].text


def test_english_decimal_and_abbreviation_are_not_sentence_ends():
    """小数点与常见缩写不切; 句末的句点要切。"""
    text = "The rate is 3.5 percent. Signed by Mr. Smith. Total 500. Done."
    sentences = [item for item in segment_text(text) if item.kind == "sentence"]
    assert len(sentences) == 4
    assert sentences[0].text == "The rate is 3.5 percent."
    assert sentences[1].text == "Signed by Mr. Smith."
    assert sentences[2].text == "Total 500."


def test_english_long_text_locates_target_sentence():
    """英文长文本（超过定位阈值）必须能定位到目标句并逐字还原。"""
    filler = (
        "The travel desk is open from Monday to Friday, and the afternoon shift ends at 18:00. "
        "Hotel bookings must carry a project code issued by the operations team. "
    )
    text = filler * 4 + "The domestic travel hotel limit is 500 yuan. " + filler * 2
    result = locate_span(
        text,
        source_id="m-en",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(quote="The domestic travel hotel limit is 500 yuan."),
        max_chars=600,
    )
    assert result.reason == "ok"
    assert text[result.start : result.end] == result.excerpt
    assert "hotel limit is 500 yuan." in result.excerpt
