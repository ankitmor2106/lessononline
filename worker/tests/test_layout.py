from app.ink.glyphs import HersheyGlyphs
from app.ink.layout import layout_markup


def test_layout_inside_writable_region_avoids_question_boxes() -> None:
    region = [20, 120, 600, 480]
    keepout = [[0, 0, 620, 90]]
    strokes = layout_markup("v = frac(ds,dt)", region, [150, 210, 270, 330, 390, 450], keepout, item_id="w0")
    assert strokes
    assert all(20 <= x <= 600 and 120 <= y <= 480 for stroke in strokes for x, y in stroke.points)
    assert all(not (stroke.bbox[0] < 620 and stroke.bbox[2] > 0 and stroke.bbox[1] < 90) for stroke in strokes)


def test_missing_glyph_has_fallback_and_custom_provider_interface() -> None:
    glyph = HersheyGlyphs().get("☃")
    assert glyph and all(len(stroke) >= 2 for stroke in glyph)
