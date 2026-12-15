"""中文断言提取的行为测试: 范围词、更正语气、原文区间与值精炼.

覆盖开发提示词 01 要求的句式: 工作日/周末偏好、显式金额修订、带起止
日期的临时例外、主语省略、逗号分句、否定、也喜欢、可能改、仅限、
「其他不变」、疑问、撤回与包含声明.
"""

from __future__ import annotations

from dmsa.memory.adapters.claim_rescue import (
    amounts_differ,
    has_amount,
    has_substantive_correction,
)
from dmsa.memory.adapters.claim_scope import (
    MODALITY_ASSERT,
    MODALITY_EXCEPT,
    MODALITY_REPLACE,
    MODALITY_RETRACT,
    MODALITY_UNCERTAIN,
    refine_fact_value,
    value_shape,
)
from dmsa.memory.adapters.claim_sentences import parse_claims

YEAR = 2026


def parse(text: str, role: str = "user"):
    """按统一默认年份解析, 返回断言列表."""
    return parse_claims(text, role=role, default_year=YEAR)


def test_preference_guards_coexist() -> None:
    """正常路径: 工作日与周末偏好拆成不同范围的两条断言, 语气并存."""
    work = parse("我喜欢在工作日喝咖啡。")
    weekend = parse("我喜欢在周末喝茶。")
    assert work[0].subject == "我"
    assert work[0].value == "咖啡"
    assert work[0].guard == (("day_class", "workday"),)
    assert work[0].modality == MODALITY_ASSERT
    assert weekend[0].guard == (("day_class", "weekend"),)


def test_explicit_replacement_with_negation_and_preserve() -> None:
    """正常路径: 改喝牛奶携带否定旧值与「周末不变」保留标记."""
    claims = parse("工作日改喝牛奶，不再喝咖啡，周末不变。")
    assert len(claims) == 1
    claim = claims[0]
    assert claim.value == "牛奶"
    assert claim.modality == MODALITY_REPLACE
    assert claim.old_value == "咖啡"
    assert claim.guard == (("day_class", "workday"),)
    assert claim.preserved is True
    # 主语省略: 留空交给写入侧继承, 不猜.
    assert claim.subject == ""


def test_amount_revision_with_valid_from() -> None:
    """正常路径: 从 2025 年起的金额修订带左闭有效日与替换语气."""
    claims = parse("从2025年起，国内出差住宿上限改为600元。")
    assert claims[0].relation == "limit"
    assert claims[0].value == "600元"
    assert claims[0].guard == (("region", "国内"),)
    assert claims[0].valid_from == "2025-01-01"
    assert claims[0].modality == MODALITY_REPLACE


def test_narrow_exception_guard() -> None:
    """正常路径: 「仅北京4月」拆出 city+month 范围与例外语气."""
    claims = parse("国内标准500元，仅北京4月为650元。")
    assert claims[0].value == "500元"
    assert claims[0].guard == ()
    assert claims[1].value == "650元"
    assert claims[1].guard == (("city", "北京"), ("month", "04"))
    assert claims[1].modality == MODALITY_EXCEPT


def test_uncertain_and_question_never_replace() -> None:
    """边界条件: 可能/疑问句整句降级为不确定, 不覆盖已确认值."""
    assert parse("可能改成650元。")[0].modality == MODALITY_UNCERTAIN
    assert parse("考虑改到九点，可以吗")[0].modality == MODALITY_UNCERTAIN
    # 也喜欢 明确并存.
    assert parse("也喜欢牛奶。")[0].modality == MODALITY_ASSERT


def test_temporary_exception_window_is_right_open() -> None:
    """边界条件: 起止日期窗口左闭右开, 「到4月30日」含当天."""
    claims = parse("4月1日到4月30日闭馆时间改为九点，平时照旧。")
    assert claims[0].valid_from == "2026-04-01"
    assert claims[0].valid_to == "2026-05-01"
    assert claims[0].preserved is True


def test_retract_keeps_no_value() -> None:
    """正常路径: 撤回只确定主语与范围, 不产生新值."""
    claims = parse("原图书馆开放安排全部作废。")
    assert claims[0].modality == MODALITY_RETRACT
    assert claims[0].subject == "图书馆"
    assert claims[0].value == ""


def test_belongs_to_declaration() -> None:
    """正常路径: 「北京属于国内」提取包含声明, 值来自输入."""
    claims = parse("北京属于国内。")
    assert claims[0].relation == "belongs_to"
    assert claims[0].subject == "北京"
    assert claims[0].value == "国内"


def test_spans_are_left_closed_intervals() -> None:
    """边界条件: 字符区间相对整条消息正文, 左闭右开且可回读原文."""
    content = "国内标准500元，仅北京4月为650元。"
    claims = parse(content)
    for claim in claims:
        piece = content[claim.span_start : claim.span_end]
        assert piece
        assert piece in content
    assert claims[0].span_start < claims[1].span_start


def test_exam_week_example_with_omitted_relation() -> None:
    """正常路径: 四月考试周例外保留关系省略标记与保留语气, 供写入侧继承."""
    claims = parse("图书馆在四月的考试周延到九点，平时照旧。")
    assert claims[0].subject == "图书馆"
    assert claims[0].relation == ""  # 关系省略, 由写入侧继承
    assert claims[0].value == "九点"
    assert ("month", "04") in claims[0].guard
    assert ("exam_week", "1") in claims[0].guard
    assert claims[0].preserved is True


def test_month_boundary_and_english_lines() -> None:
    """边界条件: 中文月份解析成 05; 纯英文句走英文词表 (搬家登记成 home 断言), 技术说明不造断言."""
    assert parse("仅北京5月为650元。")[0].guard == (("city", "北京"), ("month", "05"))
    moved = parse("Alice moved to Berlin.")
    assert [(claim.subject, claim.relation, claim.value, claim.guard) for claim in moved] == [
        ("alice", "home", "berlin", ())
    ]
    assert parse("CacheClient: Windows now uses SQLite cache instead of file cache.") == []


def test_refine_fact_value_strips_guard_words() -> None:
    """正常路径: FACT 值文本剥出范围词后得到裸值与 guard."""
    bare, guard = refine_fact_value("在工作日喝咖啡")
    assert bare == "咖啡"
    assert guard == (("day_class", "workday"),)
    bare, guard = refine_fact_value("在周末喝茶")
    assert bare == "茶"
    assert guard == (("day_class", "weekend"),)


def test_refine_fact_value_leaves_english_intact() -> None:
    """边界条件: 英文值与无范围词的值保持原样, 与旧实现兼容."""
    assert refine_fact_value("Paris") == ("Paris", ())
    assert refine_fact_value("咖啡") == ("咖啡", ())


def test_value_shape_classification() -> None:
    """边界条件: 值形态归类供省略关系时的候选匹配."""
    assert value_shape("500元") == "amount"
    assert value_shape("晚上八点") == "time"
    assert value_shape("咖啡") == "text"


def test_rescue_predicates() -> None:
    """正常与异常路径: 更正保护只认更正词与金额差异, 疑问不算."""
    assert has_substantive_correction("国内出差住宿上限改为600元")
    assert has_substantive_correction("工作日不再喝咖啡")
    assert not has_substantive_correction("考虑改成600元，可以吗")
    assert not has_substantive_correction("国内出差住宿上限为500元")
    assert has_amount("上限500元")
    assert amounts_differ("上限600元", "上限500元")
    assert not amounts_differ("上限500元", "上限500元")
    assert not amounts_differ("没有金额", "也没有钱")
