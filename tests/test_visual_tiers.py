"""多模态三档夹具、OCR 降级标注与字段正确率分档的正常、异常与边界行为。"""

from __future__ import annotations

from benchmarks.coding.visual_tiers import (
    RENDERS,
    STATIC_FIELDS,
    VALUES,
    annotate,
    expected_fields,
    field_accuracy,
    fixtures,
    render,
)


def _words(fields: list[str]) -> list[list]:
    """把字段名伪造成 OCR 词框，位置不影响标注逻辑。"""
    return [[field, 0, 0, 10, 10] for field in fields]


def test_fixtures_deterministic_and_tiered() -> None:
    """正常路径：4 值 × 2 档共 8 张确定性截图，键与真值字段齐备。"""
    kit = fixtures()
    assert set(kit) == {f"{value}_{name}" for value in VALUES for name in RENDERS}
    for key, item in kit.items():
        assert key == f"{item['value']}_{item['render']}"
        assert item["png"].startswith(b"\x89PNG")
        assert sorted(box[0] for box in item["boxes"]) == sorted(
            expected_fields(item["value"])
        )
    assert fixtures()["CODE41_clean"]["png"] == kit["CODE41_clean"]["png"]


def test_annotate_all_fields_found_is_not_degraded() -> None:
    """正常路径：真值字段全部识别时无降级、无缺失。"""
    expected = expected_fields("CODE41")
    report = annotate(expected, _words(expected))
    assert report["fields_missing"] == []
    assert report["fields_found"] == len(expected)
    assert report["ocr_degraded"] is False


def test_annotate_empty_ocr_marks_degraded() -> None:
    """异常路径：OCR 一个词都没返回时全部字段缺失。"""
    expected = expected_fields("CODE87")
    report = annotate(expected, [])
    assert report["ocr_degraded"] is True
    assert report["fields_missing"] == expected
    assert report["fields_found"] == 0


def test_annotate_missing_value_field() -> None:
    """边界：只有字段值被漏识别也算降级，缺失逐项列出。"""
    expected = expected_fields("CODE53")
    report = annotate(expected, _words(list(STATIC_FIELDS)))
    assert report["fields_missing"] == ["CODE53"]
    assert report["fields_found"] == len(expected) - 1
    assert report["ocr_degraded"] is True


def test_field_accuracy_separates_tiers() -> None:
    """正常路径：字段正确率按渲染档分开统计。"""
    full = expected_fields("CODE41")
    annotations = {
        "CODE41_clean": annotate(full, _words(full)),
        "CODE41_degraded": annotate(full, _words(list(STATIC_FIELDS))),
    }
    tiers = field_accuracy(annotations)
    assert set(tiers) == set(RENDERS)
    assert tiers["clean"]["field_accuracy"] == 1.0
    assert tiers["clean"]["degraded_images"] == 0
    assert tiers["degraded"]["field_accuracy"] == round(3 / 4, 4)
    assert tiers["degraded"]["degraded_images"] == 1


def test_field_accuracy_empty_expected_is_none() -> None:
    """边界：分母为 0 时不补零，字段正确率返回 None。"""
    tiers = field_accuracy({"weird": annotate([], [])})
    assert tiers["weird"]["field_accuracy"] is None
    assert tiers["weird"]["images"] == 1


def test_degraded_render_differs_but_boxes_match() -> None:
    """边界：降档渲染像素不同，真值词框一致。"""
    clean_png, clean_boxes = render("CODE96")
    degraded_png, degraded_boxes = render("CODE96", degraded=True)
    assert clean_png != degraded_png
    assert clean_boxes == degraded_boxes
