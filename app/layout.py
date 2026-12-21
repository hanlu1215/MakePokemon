"""Paper / card layout calculations shared by the PDF engine and preflight.

All values are millimetres.  Slot coordinates use a TOP-LEFT origin
(x to the right, y downwards) because that matches how the preview is drawn
and how people think about a page.  The PDF engine converts to ReportLab's
bottom-left coordinates with ``pdf_y = paper_h - y_top - card_h``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    "Letter": (215.9, 279.4),
}

DEFAULT_CARD_WIDTH_MM = 63.0
DEFAULT_CARD_HEIGHT_MM = 88.0
STANDARD_CARD_ASPECT = DEFAULT_CARD_WIDTH_MM / DEFAULT_CARD_HEIGHT_MM

DEFAULT_PRINT_SETTINGS: dict[str, Any] = {
    "paper": "A4",
    "card_width_mm": DEFAULT_CARD_WIDTH_MM,
    "card_height_mm": DEFAULT_CARD_HEIGHT_MM,
    "columns": 3,
    "gap_x_mm": 3.0,
    "gap_y_mm": 3.0,
    "margin_mm": 5.0,
    "cut_marks": True,
    "card_border": False,
    "back_enabled": False,
    "duplex": False,
    "flip": "long",
    "offset_x_mm": 0.0,
    "offset_y_mm": 0.0,
    "back_image": None,
    "warn_dpi": 300,
}

# Effective-DPI tolerance below ``warn_dpi``: 2% of the default 300 DPI (6 DPI).
# This accepts the official 733×1024 / 734×1024 card assets (≈296 DPI at 63×88
# mm) while still flagging genuinely soft images (e.g. 600×825 ≈ 242 DPI).
DPI_TOLERANCE = 6.0
ASPECT_WARN_TOLERANCE = 0.03
_EPS = 1e-9


@dataclass
class Layout:
    paper: str
    paper_w_mm: float
    paper_h_mm: float
    card_w_mm: float
    card_h_mm: float
    gap_x_mm: float
    gap_y_mm: float
    margin_mm: float
    columns_requested: int
    cols: int
    rows: int
    per_page: int
    grid_w_mm: float
    grid_h_mm: float
    x0_mm: float
    y0_mm: float
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def fits(self) -> bool:
        return not self.errors and self.per_page > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "paper": self.paper,
            "paper_w_mm": round(self.paper_w_mm, 4),
            "paper_h_mm": round(self.paper_h_mm, 4),
            "card_w_mm": round(self.card_w_mm, 4),
            "card_h_mm": round(self.card_h_mm, 4),
            "gap_x_mm": round(self.gap_x_mm, 4),
            "gap_y_mm": round(self.gap_y_mm, 4),
            "margin_mm": round(self.margin_mm, 4),
            "columns_requested": self.columns_requested,
            "cols": self.cols,
            "rows": self.rows,
            "per_page": self.per_page,
            "grid_w_mm": round(self.grid_w_mm, 4),
            "grid_h_mm": round(self.grid_h_mm, 4),
            "x0_mm": round(self.x0_mm, 4),
            "y0_mm": round(self.y0_mm, 4),
            "remaining_x_mm": round(self.paper_w_mm - self.grid_w_mm, 4),
            "remaining_y_mm": round(self.paper_h_mm - self.grid_h_mm, 4),
            "fits": self.fits,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
        }


def _num(settings: Mapping[str, Any], key: str, default: float) -> float:
    try:
        value = settings.get(key, default)
        if value is None or isinstance(value, bool):
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _int(settings: Mapping[str, Any], key: str, default: int) -> int:
    try:
        value = settings.get(key, default)
        if value is None or isinstance(value, bool):
            return int(default)
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def compute_layout(settings: Mapping[str, Any] | None) -> Layout:
    merged: dict[str, Any] = dict(DEFAULT_PRINT_SETTINGS)
    if settings:
        merged.update({k: v for k, v in dict(settings).items() if k in DEFAULT_PRINT_SETTINGS})
    warnings: list[str] = []
    errors: list[str] = []

    paper = str(merged.get("paper") or "A4")
    if paper not in PAPER_SIZES_MM:
        errors.append(f"不支持的纸张类型“{paper}”，可选 A4 / A5 / Letter。")
        paper = "A4"
    paper_w, paper_h = PAPER_SIZES_MM[paper]

    card_w = _num(merged, "card_width_mm", DEFAULT_CARD_WIDTH_MM)
    card_h = _num(merged, "card_height_mm", DEFAULT_CARD_HEIGHT_MM)
    gap_x = max(0.0, _num(merged, "gap_x_mm", 3.0))
    gap_y = max(0.0, _num(merged, "gap_y_mm", 3.0))
    margin = max(0.0, _num(merged, "margin_mm", 5.0))
    columns_requested = _int(merged, "columns", 3)

    if card_w <= 0 or card_h <= 0:
        errors.append("卡牌尺寸必须大于 0。")
        card_w = card_w if card_w > 0 else DEFAULT_CARD_WIDTH_MM
        card_h = card_h if card_h > 0 else DEFAULT_CARD_HEIGHT_MM
    if columns_requested < 1:
        errors.append("列数必须至少为 1。")
        columns_requested = 1
    if columns_requested > 12:
        columns_requested = 12
        warnings.append("列数已限制为 12。")

    avail_w = paper_w - 2 * margin
    avail_h = paper_h - 2 * margin

    cols = 0
    rows = 0
    if avail_w <= 0 or avail_h <= 0:
        errors.append("页面边距过大，没有可用排版区域。")
    else:
        if card_w > avail_w + _EPS:
            errors.append(
                f"卡牌宽度 {card_w:g} mm 超出 {paper} 页面可用宽度 {avail_w:g} mm。"
            )
        else:
            capacity_cols = int((avail_w + gap_x + _EPS) // (card_w + gap_x))
            capacity_cols = max(1, capacity_cols)
            cols = min(columns_requested, capacity_cols)
            if cols < columns_requested:
                warnings.append(
                    f"{paper} 页面在 {margin:g} mm 边距下每行最多容纳 {capacity_cols} 列，"
                    f"列数已从 {columns_requested} 自动调整为 {cols}。"
                )
        if card_h > avail_h + _EPS:
            errors.append(
                f"卡牌高度 {card_h:g} mm 超出 {paper} 页面可用高度 {avail_h:g} mm。"
            )
            rows = 0
        else:
            rows = int((avail_h + gap_y + _EPS) // (card_h + gap_y))
            if rows < 1:
                errors.append("页面可用高度不足以放置一张卡牌。")
                rows = 0

    if cols < 1 or rows < 1:
        grid_w = grid_h = x0 = y0 = 0.0
        per_page = 0
    else:
        per_page = cols * rows
        grid_w = cols * card_w + (cols - 1) * gap_x
        grid_h = rows * card_h + (rows - 1) * gap_y
        if grid_w > paper_w - 2 * margin + 1e-6:
            errors.append("排版宽度超出页面可用宽度，请减小卡牌尺寸、间距或列数。")
        if grid_h > paper_h - 2 * margin + 1e-6:
            errors.append("排版高度超出页面可用高度，请减小卡牌尺寸或间距。")
        x0 = (paper_w - grid_w) / 2.0
        y0 = (paper_h - grid_h) / 2.0

    return Layout(
        paper=paper,
        paper_w_mm=paper_w,
        paper_h_mm=paper_h,
        card_w_mm=card_w,
        card_h_mm=card_h,
        gap_x_mm=gap_x,
        gap_y_mm=gap_y,
        margin_mm=margin,
        columns_requested=columns_requested,
        cols=cols,
        rows=rows,
        per_page=per_page,
        grid_w_mm=grid_w,
        grid_h_mm=grid_h,
        x0_mm=x0,
        y0_mm=y0,
        warnings=warnings,
        errors=errors,
    )


def slot_position(
    layout: Layout,
    index: int,
    *,
    mirror_x: bool = False,
    mirror_y: bool = False,
    offset_x_mm: float = 0.0,
    offset_y_mm: float = 0.0,
) -> tuple[float, float, float, float]:
    """Return (x_left, y_top, width, height) in mm for a slot index.

    ``mirror_x`` is used for long-edge duplex flipping (content mirrored
    horizontally), ``mirror_y`` for short-edge flipping.  Offsets shift the
    slot to the right (positive x) / down (positive y) on the back page.
    """
    if index < 0 or index >= layout.per_page:
        raise IndexError(f"slot index {index} out of range 0..{layout.per_page - 1}")
    col = index % layout.cols
    row = index // layout.cols
    x = layout.x0_mm + col * (layout.card_w_mm + layout.gap_x_mm)
    y = layout.y0_mm + row * (layout.card_h_mm + layout.gap_y_mm)
    if mirror_x:
        x = layout.paper_w_mm - x - layout.card_w_mm
    if mirror_y:
        y = layout.paper_h_mm - y - layout.card_h_mm
    x += offset_x_mm
    y += offset_y_mm
    return x, y, layout.card_w_mm, layout.card_h_mm


def top_rect_to_pdf(paper_h_mm: float, rect_top: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Convert top-left-origin (x, y_top, w, h) to bottom-left (x, y, w, h)."""
    x, y_top, w, h = rect_top
    return x, paper_h_mm - y_top - h, w, h


def page_count(total_cards: int, per_page: int) -> int:
    if total_cards <= 0 or per_page <= 0:
        return 0
    return (total_cards + per_page - 1) // per_page


def aspect_mismatch(image_w: int, image_h: int, card_w_mm: float, card_h_mm: float) -> float:
    """Relative difference between image and card aspect ratios (0 = perfect)."""
    if image_w <= 0 or image_h <= 0 or card_w_mm <= 0 or card_h_mm <= 0:
        return 0.0
    image_aspect = image_w / image_h
    card_aspect = card_w_mm / card_h_mm
    return abs(image_aspect - card_aspect) / card_aspect


def effective_dpi(image_w: int, image_h: int, card_w_mm: float, card_h_mm: float) -> float:
    if image_w <= 0 or image_h <= 0 or card_w_mm <= 0 or card_h_mm <= 0:
        return 0.0
    dpi_w = image_w / (card_w_mm / 25.4)
    dpi_h = image_h / (card_h_mm / 25.4)
    return min(dpi_w, dpi_h)
