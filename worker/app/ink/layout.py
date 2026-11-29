"""Mini-markup to positioned, ordered vector strokes."""

from dataclasses import dataclass
from typing import Any

from app.ink.glyphs import GlyphProvider, HersheyGlyphs, Point
from app.ink.markup import Node, safe_parse


@dataclass
class Stroke:
    points: list[Point]
    pen_down: bool = True
    item_id: str = ""
    width_factor: float = 1.0
    alpha: float = 1.0

    @property
    def length(self) -> float:
        return sum(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(self.points, self.points[1:]))

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        if not self.points:
            return (0, 0, 0, 0)
        xs, ys = zip(*self.points)
        return (min(xs), min(ys), max(xs), max(ys))


def _measure(node: Node, em: float) -> float:
    if node.kind == "glyph":
        return em * (0.40 if node.value in "il.,:;!'" else 0.70)
    if node.kind == "space":
        return em * (0.22 if node.value == "thin" else 0.38)
    if node.kind == "break":
        return 0.0
    if node.kind in {"seq", "group"}:
        return sum(_measure(child, em) for child in node.children)
    if node.kind == "script":
        return _measure(node.children[0], em) + 0.62 * _measure(node.children[1], em * 0.65)
    if node.kind == "frac":
        return max(_measure(child, em * 0.68) for child in node.children) + em * 0.3
    if node.kind == "sqrt":
        return _measure(node.children[0], em) + em * 0.65
    return 0.0


def _intersects(box: tuple[float, float, float, float], keepout: list[int]) -> bool:
    return box[0] < keepout[2] and box[2] > keepout[0] and box[1] < keepout[3] and box[3] > keepout[1]


class _Painter:
    def __init__(self, provider: GlyphProvider, em: float, left: float, right: float,
                 baselines: list[float], item_id: str) -> None:
        self.provider, self.em = provider, em
        self.left, self.right = left, right
        self.baselines = baselines or [em]
        self.line_index = 0
        self.x = left
        self.baseline = self.baselines[0]
        self.strokes: list[Stroke] = []
        self.item_id = item_id
        self.overflow = False

    def _line(self) -> None:
        self.line_index += 1
        if self.line_index >= len(self.baselines):
            self.overflow = True
        self.x = self.left
        self.baseline = self.baselines[min(self.line_index, len(self.baselines) - 1)]

    def _append(self, points: list[Point], width_factor: float = 1.0, alpha: float = 1.0) -> None:
        if len(points) >= 2:
            self.strokes.append(Stroke(points, True, self.item_id, width_factor, alpha))

    def _glyph(self, char: str, x: float, baseline: float, em: float, width: float | None = None) -> None:
        width = width if width is not None else (em * (0.40 if char in "il.,:;!'" else 0.70))
        for path in self.provider.get(char):
            points = [(x + px * width, baseline - em + py * em) for px, py in path]
            self._append(points)

    def draw(self, node: Node, em: float | None = None) -> None:
        em = em or self.em
        if node.kind == "break":
            self._line()
            return
        width = _measure(node, em)
        if node.kind != "space" and width > 0 and self.x + width > self.right and self.x > self.left:
            self._line()
        if node.kind == "glyph":
            self._glyph(node.value, self.x, self.baseline, em)
            self.x += width
        elif node.kind == "space":
            self.x += width
        elif node.kind in {"seq", "group"}:
            for child in node.children:
                self.draw(child, em)
        elif node.kind == "script":
            base, script = node.children
            start = self.x
            self.draw(base, em)
            after_base = self.x
            script_em = em * 0.65
            script_width = _measure(script, script_em)
            self.x = start + max(0.55 * _measure(base, em), after_base - start - em * 0.18)
            old_base = self.baseline
            self.baseline = old_base + (-0.45 * em if node.value == "sup" else 0.24 * em)
            self.draw(script, script_em)
            self.baseline = old_base
            self.x = max(after_base, self.x) + script_width * 0.08
        elif node.kind == "frac":
            width = max(_measure(child, em * 0.68) for child in node.children) + 0.3 * em
            x0 = self.x
            numerator, denominator = node.children
            old_x, old_base = self.x, self.baseline
            self.x = x0 + (width - _measure(numerator, em * 0.68)) / 2
            self.baseline = old_base - 0.18 * em
            self.draw(numerator, em * 0.68)
            self._append([(x0, old_base + 0.04 * em), (x0 + width, old_base + 0.04 * em)])
            self.x = x0 + (width - _measure(denominator, em * 0.68)) / 2
            self.baseline = old_base + 0.75 * em
            self.draw(denominator, em * 0.68)
            self.x, self.baseline = old_x + width, old_base
        elif node.kind == "sqrt":
            x0 = self.x
            content_width = _measure(node.children[0], em)
            self._append([(x0, self.baseline - 0.52 * em), (x0 + 0.16 * em, self.baseline - 0.5 * em),
                          (x0 + 0.34 * em, self.baseline + 0.02 * em),
                          (x0 + 0.58 * em, self.baseline - 0.96 * em),
                          (x0 + content_width + 0.56 * em, self.baseline - 0.96 * em)])
            self.x += 0.65 * em
            self.draw(node.children[0], em)


def layout_markup(
    text: str,
    region: list[int],
    line_grid: list[int],
    keepout_boxes: list[list[int]],
    *,
    scale: float = 1.0,
    line_hint: int | None = None,
    indent: float = 0.0,
    item_id: str = "",
    provider: GlyphProvider | None = None,
) -> list[Stroke]:
    """Place strokes on the line grid and move them down to avoid OCR text."""
    provider = provider or HersheyGlyphs()
    node = safe_parse(text)
    base_index = max(0, min(line_hint or 0, len(line_grid) - 1)) if line_grid else 0
    x_left, y_top, x_right, y_bottom = region
    line_height = max(14.0, (line_grid[1] - line_grid[0]) if len(line_grid) > 1 else (y_bottom-y_top) * 0.07)
    for factor in (1.0, 0.85, 0.70):
        em = max(10.0, line_height * 0.67 * scale * factor)
        left = x_left + indent * em
        baselines = line_grid[base_index:] if line_grid else [y_top + line_height]
        painter = _Painter(provider, em, left, x_right, baselines, item_id)
        painter.draw(node)
        if not painter.strokes:
            return []
        boxes = [stroke.bbox for stroke in painter.strokes]
        inside = all(box[0] >= x_left and box[2] <= x_right and box[1] >= y_top and box[3] <= y_bottom for box in boxes)
        collision = any(_intersects(box, keepout) for box in boxes for keepout in keepout_boxes)
        if inside and not collision and not painter.overflow:
            return painter.strokes
    # A second narrow column is the final collision-avoidance option.
    mid = (x_left + x_right) / 2
    painter = _Painter(provider, max(10.0, line_height * 0.47 * scale), mid, x_right, line_grid[base_index:] if line_grid else [y_top + line_height], item_id)
    painter.draw(node)
    boxes = [stroke.bbox for stroke in painter.strokes]
    inside = all(box[0] >= mid and box[2] <= x_right and box[1] >= y_top and box[3] <= y_bottom for box in boxes)
    collision = any(_intersects(box, keepout) for box in boxes for keepout in keepout_boxes)
    return painter.strokes if inside and not collision and not painter.overflow else []

