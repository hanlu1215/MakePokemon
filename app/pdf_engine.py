"""Print layout engine: preflight checks, front/back PDFs, crop marks, calibration.

All geometry is computed in millimetres and converted to PDF points only at the
drawing boundary (``mm`` from ReportLab).  Card images are fitted into the
63 × 88 mm slot while preserving their own aspect ratio — never stretched.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from PIL import Image
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas

from .layout import (
    ASPECT_WARN_TOLERANCE,
    DPI_TOLERANCE,
    Layout,
    aspect_mismatch,
    compute_layout,
    effective_dpi,
    page_count,
    slot_position,
    top_rect_to_pdf,
)
from .schemas import PrintSettings, merge_print_settings

PRINTABLE_STATUSES = {"MATCHED", "MANUAL"}
STATUS_LABELS = {
    "MATCHED": "已确认",
    "AMBIGUOUS": "多候选待确认",
    "NOT_FOUND": "未找到",
    "MANUAL": "手动图片",
    "SKIPPED": "已跳过",
}

CROP_OFFSET_MM = 0.8
CROP_LENGTH_MM = 1.8
CROP_LINE_WIDTH_PT = 0.25
BORDER_LINE_WIDTH_PT = 0.25
CONTENT_MARGIN_MM = 11.0  # distance of calibration content from the paper edge


class PdfError(Exception):
    """Base error for PDF generation."""


class PdfBlockedError(PdfError):
    def __init__(self, errors: list[str], preflight: dict[str, Any] | None = None) -> None:
        super().__init__("；".join(errors))
        self.errors = errors
        self.preflight = preflight or {}


class PdfLowResAckRequired(PdfError):
    def __init__(self, preflight: dict[str, Any]) -> None:
        super().__init__("存在低分辨率图片，需要用户确认后才能导出。")
        self.preflight = preflight


@dataclass(frozen=True)
class PrintCard:
    item_id: int | None
    name: str
    image_path: Path
    image_width: int
    image_height: int
    dpi: float
    aspect_dev: float


def _normalized_settings(raw: dict[str, Any] | None) -> tuple[PrintSettings, dict[str, Any]]:
    model = merge_print_settings(raw or {}, None)
    return model, model.to_storage()


def media_url_to_rel(url: str | None) -> str | None:
    """Inverse of ``image_utils.media_url`` for the generated /media URLs."""
    if not url:
        return None
    value = str(url)
    prefix = "/media/"
    if not value.startswith(prefix):
        return None
    rest = unquote(value[len(prefix):])
    if "/" not in rest:
        return None
    parts = rest.split("/")
    if len(parts) != 2 or parts[0] not in ("cards", "uploads", "back"):
        return None
    folder, name = parts
    if not name or ".." in name or "\\" in name:
        return None
    return f"{folder}/{name}"


def _safe_data_file(data_dir: Path, rel: str | None) -> Path | None:
    if not rel:
        return None
    data_root = Path(data_dir).resolve()
    try:
        path = (data_root / rel).resolve()
        path.relative_to(data_root)
    except (ValueError, OSError):
        return None
    return path if path.is_file() else None


def _image_size(path: Path) -> tuple[int, int] | None:
    try:
        with Image.open(path) as image:
            return int(image.size[0]), int(image.size[1])
    except Exception:
        return None


def _back_image_rel(settings: dict[str, Any]) -> str | None:
    rel = settings.get("back_image")
    if not rel:
        return None
    rel = str(rel).replace("\\", "/").lstrip("/")
    if not rel.startswith("back/") or ".." in rel.split("/"):
        return None
    return rel


def collect_print_cards(
    deck_data: dict[str, Any], data_dir: Path, layout: Layout
) -> tuple[list[PrintCard], list[str]]:
    """Expand deck items into individual card copies and report blocking issues."""
    cards: list[PrintCard] = []
    errors: list[str] = []

    for item in deck_data.get("items") or []:
        status = str(item.get("status") or "")
        if status == "SKIPPED":
            continue
        effective = item.get("effective_print_quantity")
        if effective is None:
            pq = int(item.get("print_quantity") or 0)
            effective = 0 if status == "SKIPPED" else max(0, pq)
        effective = int(effective or 0)
        if effective <= 0:
            continue
        name = str(item.get("name") or "未命名卡牌")
        if status not in PRINTABLE_STATUSES:
            label = STATUS_LABELS.get(status, status or "未知状态")
            errors.append(
                f"「{name}」尚未完成匹配（{label}），请先确认卡牌、上传替换图片或将其跳过。"
            )
            continue
        rel = media_url_to_rel(item.get("image_url"))
        path = _safe_data_file(data_dir, rel)
        if path is None:
            errors.append(f"「{name}」缺少可用的卡牌图片文件，请重新搜索或手动上传图片。")
            continue
        dims = None
        try:
            iw = int(item.get("image_width") or 0)
            ih = int(item.get("image_height") or 0)
            if iw > 0 and ih > 0:
                dims = (iw, ih)
        except (TypeError, ValueError):
            dims = None
        if dims is None:
            dims = _image_size(path)
        if dims is None or dims[0] <= 0 or dims[1] <= 0:
            errors.append(f"「{name}」的图片文件已损坏或无法读取，请重新上传图片。")
            continue
        iw, ih = dims
        dpi = effective_dpi(iw, ih, layout.card_w_mm, layout.card_h_mm)
        dev = aspect_mismatch(iw, ih, layout.card_w_mm, layout.card_h_mm)
        card = PrintCard(
            item_id=item.get("id"),
            name=name,
            image_path=path,
            image_width=iw,
            image_height=ih,
            dpi=dpi,
            aspect_dev=dev,
        )
        cards.extend([card] * effective)
    return cards, errors


def preflight(
    deck_data: dict[str, Any], mode: str = "both", data_dir: Path | None = None
) -> dict[str, Any]:
    """Validate everything needed to print and compute page counts."""
    if mode not in ("both", "front", "back"):
        raise ValueError(f"unsupported export mode: {mode}")
    resolved_data_dir = (
        Path(data_dir)
        if data_dir is not None
        else Path(deck_data.get("_data_dir") or (Path.cwd() / "data"))
    )
    settings_model, settings = _normalized_settings(deck_data.get("settings"))
    layout = compute_layout(settings)
    errors: list[str] = list(layout.errors)
    warnings: list[str] = list(layout.warnings)
    low_res: list[dict[str, Any]] = []
    aspect_warnings: list[dict[str, Any]] = []

    duplex_requested = bool(settings.get("duplex"))
    back_enabled = bool(settings.get("back_enabled"))
    duplex_active = duplex_requested and back_enabled

    if mode == "both" and duplex_requested and not back_enabled:
        errors.append(
            "已开启“正反面打印”，但“卡背图”开关未打开。请上传卡背图片并启用卡背图，或关闭正反面打印。"
        )

    back_required = mode == "back" or (mode == "both" and duplex_requested)
    if mode == "back" and not back_enabled:
        errors.append("未启用卡背图，无法导出背面 PDF。请先在打印设置中上传并启用卡背图。")

    back_rel = _back_image_rel(settings)
    back_path: Path | None = None
    if back_required:
        if not back_rel:
            errors.append("尚未上传卡背图片，请先在打印设置中上传统一卡背。")
        else:
            back_path = _safe_data_file(resolved_data_dir, back_rel)
            if back_path is None:
                errors.append("卡背图片文件不存在，请重新上传卡背图片。")
            else:
                back_dims = _image_size(back_path)
                if back_dims is None:
                    errors.append("卡背图片无法读取，请重新上传。")
                else:
                    bw, bh = back_dims
                    b_dpi = effective_dpi(bw, bh, layout.card_w_mm, layout.card_h_mm)
                    b_dev = aspect_mismatch(bw, bh, layout.card_w_mm, layout.card_h_mm)
                    if b_dpi < settings_model.warn_dpi - DPI_TOLERANCE:
                        message = (
                            f"卡背图片分辨率偏低：{bw}×{bh} px，按当前卡牌尺寸打印约为 {b_dpi:.0f} DPI"
                            f"（建议 ≥ {settings_model.warn_dpi} DPI）。"
                        )
                        low_res.append(
                            {
                                "item_id": None,
                                "name": "卡背图片",
                                "dpi": round(b_dpi, 1),
                                "width": bw,
                                "height": bh,
                                "message": message,
                            }
                        )
                        warnings.append(message)
                    if b_dev > ASPECT_WARN_TOLERANCE:
                        message = (
                            f"卡背图片比例与卡牌尺寸不一致（偏差 {b_dev:.0%}），将保持比例居中留白，不会被拉伸。"
                        )
                        aspect_warnings.append(
                            {
                                "item_id": None,
                                "name": "卡背图片",
                                "deviation": round(b_dev, 4),
                                "message": message,
                            }
                        )
                        warnings.append(message)

    cards, card_errors = collect_print_cards(deck_data, resolved_data_dir, layout)
    errors.extend(card_errors)

    seen_cards: set[Any] = set()
    for card in cards:
        marker = card.item_id if card.item_id is not None else card.name
        if marker in seen_cards:
            continue
        seen_cards.add(marker)
        if card.dpi < settings_model.warn_dpi - DPI_TOLERANCE:
            message = (
                f"「{card.name}」图片分辨率偏低：{card.image_width}×{card.image_height} px，"
                f"按当前卡牌尺寸打印约为 {card.dpi:.0f} DPI（建议 ≥ {settings_model.warn_dpi} DPI）。"
            )
            low_res.append(
                {
                    "item_id": card.item_id,
                    "name": card.name,
                    "dpi": round(card.dpi, 1),
                    "width": card.image_width,
                    "height": card.image_height,
                    "message": message,
                }
            )
            warnings.append(message)
        if card.aspect_dev > ASPECT_WARN_TOLERANCE:
            message = (
                f"「{card.name}」图片比例与卡牌尺寸不一致（偏差 {card.aspect_dev:.0%}），"
                "将保持图片原始比例居中留白，不会被拉伸。"
            )
            aspect_warnings.append(
                {
                    "item_id": card.item_id,
                    "name": card.name,
                    "deviation": round(card.aspect_dev, 4),
                    "message": message,
                }
            )
            warnings.append(message)

    total_copies = len(cards)
    if total_copies == 0 and not errors:
        errors.append("没有需要打印的卡牌。请先在“卡牌匹配”页为至少一张卡牌设置大于 0 的打印份数。")

    per_page = layout.per_page if layout.fits else 0
    front_pages = page_count(total_copies, per_page) if per_page else 0
    back_needed = mode == "back" or (mode == "both" and duplex_requested)
    back_pages = front_pages if back_needed else 0
    if mode == "front":
        pages = front_pages
    elif mode == "back":
        pages = back_pages
    else:
        pages = front_pages + (back_pages if duplex_active else 0)

    # Deck-level notes (e.g. not exactly 60 cards) are non-blocking.
    for note in (deck_data.get("stats") or {}).get("warnings") or []:
        if "不是标准的 60 张" in str(note) and note not in warnings:
            warnings.append(str(note))

    # de-duplicate warnings while keeping order
    warnings = list(dict.fromkeys(warnings))
    errors = list(dict.fromkeys(errors))

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "low_res": low_res,
        "aspect_warnings": aspect_warnings,
        "needs_low_res_ack": bool(low_res),
        "total_cards": total_copies,
        "print_entries": len({(c.item_id, c.name) for c in cards}),
        "per_page": per_page,
        "front_pages": front_pages,
        "back_pages": back_pages,
        "pages": pages,
        "mode": mode,
        "duplex_active": duplex_active,
        "back_required": back_needed,
        "back_url": f"/media/{back_rel}" if (back_rel and back_path) else None,
        "layout": layout.to_dict(),
        "warn_dpi": settings_model.warn_dpi,
    }


def _fit_rect(rect_pdf: tuple[float, float, float, float], img_w: int, img_h: int) -> tuple[float, float, float, float]:
    """Fit an image inside a PDF-space rect preserving aspect, centered."""
    x, y, w, h = rect_pdf
    if img_w <= 0 or img_h <= 0:
        return x, y, w, h
    scale = min(w / img_w, h / img_h)
    dw = img_w * scale
    dh = img_h * scale
    return x + (w - dw) / 2.0, y + (h - dh) / 2.0, dw, dh


def _draw_card_image(
    c: rl_canvas.Canvas, path: Path, rect_pdf: tuple[float, float, float, float]
) -> None:
    dims = _image_size(path)
    if dims is None:
        raise PdfError(f"无法读取图片：{path.name}")
    dx, dy, dw, dh = _fit_rect(rect_pdf, dims[0], dims[1])
    c.drawImage(
        str(path),
        dx * mm,
        dy * mm,
        width=dw * mm,
        height=dh * mm,
        mask="auto",
        preserveAspectRatio=False,
    )


def _draw_border(c: rl_canvas.Canvas, rect_pdf: tuple[float, float, float, float]) -> None:
    x, y, w, h = rect_pdf
    c.saveState()
    c.setLineWidth(BORDER_LINE_WIDTH_PT)
    c.setStrokeColorRGB(0.25, 0.25, 0.25)
    c.rect(x * mm, y * mm, w * mm, h * mm, stroke=1, fill=0)
    c.restoreState()


def _segments_intersect_rect(
    x1: float, y1: float, x2: float, y2: float, rect: tuple[float, float, float, float]
) -> bool:
    """Axis-aligned segment vs closed rect (touching a neighbour counts as overlap)."""
    rx, ry, rw, rh = rect
    eps = 1e-6
    sx1, sx2 = sorted((x1, x2))
    sy1, sy2 = sorted((y1, y2))
    return not (
        sx2 < rx - eps or sx1 > rx + rw + eps or sy2 < ry - eps or sy1 > ry + rh + eps
    )


def _crop_mark_segments(
    layout: Layout, count: int, paper_w: float, paper_h: float
) -> list[tuple[float, float, float, float]]:
    """Crop-mark segments in top-left-origin mm, skipping collisions with cards."""
    rects = [
        slot_position(layout, i)[:2] + (layout.card_w_mm, layout.card_h_mm)
        for i in range(count)
    ]
    off, length = CROP_OFFSET_MM, CROP_LENGTH_MM
    segments: list[tuple[float, float, float, float]] = []
    for idx, (x, y, w, h) in enumerate(rects):
        corners = [
            (x, y, -1, -1),
            (x + w, y, 1, -1),
            (x, y + h, -1, 1),
            (x + w, y + h, 1, 1),
        ]
        for cx, cy, sx, sy in corners:
            # Horizontal tick pointing outward from the corner.
            hx1, hx2 = (cx - off - length, cx - off) if sx < 0 else (cx + off, cx + off + length)
            candidates = [
                (hx1, cy, hx2, cy),
                (cx, cy - off - length, cx, cy - off) if sy < 0 else (cx, cy + off, cx, cy + off + length),
            ]
            for x1, y1, x2, y2 in candidates:
                if min(x1, x2) < -1e-6 or max(x1, x2) > paper_w + 1e-6:
                    continue
                if min(y1, y2) < -1e-6 or max(y1, y2) > paper_h + 1e-6:
                    continue
                blocked = False
                for other_idx, rect in enumerate(rects):
                    if other_idx == idx:
                        continue
                    if _segments_intersect_rect(x1, y1, x2, y2, rect):
                        blocked = True
                        break
                if not blocked:
                    segments.append((x1, y1, x2, y2))
    return segments


def _draw_crop_marks(c: rl_canvas.Canvas, layout: Layout, count: int) -> None:
    segments = _crop_mark_segments(layout, count, layout.paper_w_mm, layout.paper_h_mm)
    if not segments:
        return
    c.saveState()
    c.setLineWidth(CROP_LINE_WIDTH_PT)
    c.setStrokeColorRGB(0.3, 0.3, 0.3)
    c.setLineCap(0)
    for x1, y1, x2, y2 in segments:
        c.line(x1 * mm, (layout.paper_h_mm - y1) * mm, x2 * mm, (layout.paper_h_mm - y2) * mm)
    c.restoreState()


def _draw_front_page(
    c: rl_canvas.Canvas,
    layout: Layout,
    settings: dict[str, Any],
    cards: list[PrintCard],
) -> None:
    for slot_index, card in enumerate(cards):
        rect_top = slot_position(layout, slot_index)
        rect_pdf = top_rect_to_pdf(layout.paper_h_mm, rect_top)
        _draw_card_image(c, card.image_path, rect_pdf)
        if settings.get("card_border"):
            _draw_border(c, rect_pdf)
    if settings.get("cut_marks"):
        _draw_crop_marks(c, layout, len(cards))


def _draw_back_page(
    c: rl_canvas.Canvas,
    layout: Layout,
    settings: dict[str, Any],
    back_path: Path,
    occupied: int,
    *,
    flip: str,
) -> None:
    mirror_x = flip == "long"
    mirror_y = flip == "short"
    offset_x = float(settings.get("offset_x_mm") or 0.0)
    offset_y = float(settings.get("offset_y_mm") or 0.0)
    for slot_index in range(occupied):
        rect_top = slot_position(
            layout,
            slot_index,
            mirror_x=mirror_x,
            mirror_y=mirror_y,
            offset_x_mm=offset_x,
            offset_y_mm=offset_y,
        )
        rect_pdf = top_rect_to_pdf(layout.paper_h_mm, rect_top)
        _draw_card_image(c, back_path, rect_pdf)
        if settings.get("card_border"):
            _draw_border(c, rect_pdf)


def _new_canvas(output_path: Path, layout: Layout, title: str) -> rl_canvas.Canvas:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    page_size = (layout.paper_w_mm * mm, layout.paper_h_mm * mm)
    c = rl_canvas.Canvas(str(output_path), pagesize=page_size, pageCompression=1)
    c.setTitle(title)
    c.setAuthor("Pokemon TCG Print Studio")
    c.setSubject("Trading card print sheet")
    return c


def generate_pdf(
    deck_data: dict[str, Any],
    mode: str,
    output_path: Path,
    *,
    data_dir: Path | None = None,
    allow_low_res: bool = False,
) -> dict[str, Any]:
    """Render a print-ready PDF.  Raises PdfBlockedError / PdfLowResAckRequired."""
    resolved_data_dir = (
        Path(data_dir)
        if data_dir is not None
        else Path(deck_data.get("_data_dir") or (Path.cwd() / "data"))
    )
    pre = preflight(deck_data, mode, data_dir=resolved_data_dir)
    if not pre["ok"]:
        raise PdfBlockedError(pre["errors"], pre)
    if pre["needs_low_res_ack"] and not allow_low_res:
        raise PdfLowResAckRequired(pre)

    _, settings = _normalized_settings(deck_data.get("settings"))
    layout = compute_layout(settings)
    cards, _ = collect_print_cards(deck_data, resolved_data_dir, layout)
    per_page = layout.per_page
    front_pages = pre["front_pages"]
    duplex_active = pre["duplex_active"]
    back_needed = mode == "back" or (mode == "both" and duplex_active)
    back_path: Path | None = None
    if back_needed:
        back_rel = _back_image_rel(settings)
        back_path = _safe_data_file(resolved_data_dir, back_rel) if back_rel else None
        if back_path is None:
            raise PdfBlockedError(["卡背图片缺失，无法生成背面。"], pre)

    output_path = Path(output_path)
    c = _new_canvas(output_path, layout, f"Pokemon TCG Print Studio ({mode})")
    pages_written = 0

    def front_page(page_index: int) -> None:
        nonlocal pages_written
        chunk = cards[page_index * per_page : (page_index + 1) * per_page]
        _draw_front_page(c, layout, settings, chunk)
        c.showPage()
        pages_written += 1

    def back_page(occupied: int) -> None:
        nonlocal pages_written
        assert back_path is not None
        _draw_back_page(
            c, layout, settings, back_path, occupied, flip=str(settings.get("flip") or "long")
        )
        c.showPage()
        pages_written += 1

    if mode == "front":
        for p in range(front_pages):
            front_page(p)
    elif mode == "back":
        for p in range(front_pages):
            occupied = len(cards[p * per_page : (p + 1) * per_page])
            back_page(occupied)
    else:  # both
        for p in range(front_pages):
            front_page(p)
            if duplex_active:
                occupied = len(cards[p * per_page : (p + 1) * per_page])
                back_page(occupied)
        # If duplex was requested but blocked, preflight would have raised.
        if not duplex_active and pages_written == 0:  # pragma: no cover - defensive
            raise PdfBlockedError(["没有可生成的页面。"], pre)

    c.save()
    if pages_written != pre["pages"]:
        raise PdfError(f"内部错误：页面数不一致（写入 {pages_written}，预期 {pre['pages']}）。")

    size_bytes = output_path.stat().st_size
    return {
        "pages": pages_written,
        "front_pages": front_pages if mode in ("both", "front") else 0,
        "back_pages": front_pages if back_needed else 0,
        "total_cards": pre["total_cards"],
        "size_bytes": size_bytes,
        "mode": mode,
        "duplex_active": duplex_active,
        "low_res_acknowledged": bool(pre["needs_low_res_ack"] and allow_low_res),
        "warnings": pre["warnings"],
        "low_res": pre["low_res"],
        "layout": pre["layout"],
    }


# --------------------------------------------------------------------- calibration
def _test_card_label(index: int, cols: int) -> str:
    col = index % cols
    row = index // cols
    return f"{chr(ord('A') + col)}{row + 1}"


def _draw_test_card(
    c: rl_canvas.Canvas,
    layout: Layout,
    rect_top: tuple[float, float, float, float],
    *,
    kind: str,
    slot_label: str,
    flip: str | None = None,
) -> None:
    x, y, w, h = rect_top  # top-origin mm
    px = x * mm
    py = (layout.paper_h_mm - y - h) * mm
    pw = w * mm
    ph = h * mm

    c.saveState()
    if kind == "front":
        fill = (0.99, 0.95, 0.86)
        stroke = (0.75, 0.42, 0.05)
    else:
        fill = (0.86, 0.93, 0.99)
        stroke = (0.10, 0.38, 0.70)
    c.setFillColorRGB(*fill)
    c.setStrokeColorRGB(*stroke)
    c.setLineWidth(0.8)
    c.rect(px, py, pw, ph, stroke=1, fill=1)

    # Center crosshair + circle (for measuring offset with a ruler).
    cx = px + pw / 2
    cy = py + ph / 2
    c.setStrokeColorRGB(0.15, 0.15, 0.15)
    c.setLineWidth(0.35)
    c.line(cx - 9 * mm, cy, cx + 9 * mm, cy)
    c.line(cx, cy - 9 * mm, cx, cy + 9 * mm)
    c.circle(cx, cy, 2.2 * mm, stroke=1, fill=0)

    # Asymmetric orientation markers.
    c.setFillColorRGB(0.1, 0.1, 0.1)
    c.rect(px + 3 * mm, py + ph - 8 * mm, 5 * mm, 5 * mm, stroke=0, fill=1)  # top-left block
    c.setFillColorRGB(*stroke)
    c.circle(px + pw - 5.5 * mm, py + ph - 5.5 * mm, 2.5 * mm, stroke=1, fill=0)  # top-right ring
    c.setFillColorRGB(0.85, 0.2, 0.2)
    c.rect(px + 4 * mm, py + 4 * mm, 3 * mm, 3 * mm, stroke=0, fill=1)  # bottom-left red block

    # Text
    c.setFillColorRGB(0.05, 0.05, 0.05)
    title = "FRONT" if kind == "front" else "BACK"
    c.setFont("Helvetica-Bold", 16)
    c.drawCentredString(cx, py + ph - 24 * mm, title)
    c.setFont("Helvetica-Bold", 30)
    c.drawCentredString(cx, cy + 14 * mm, slot_label)
    c.setFont("Helvetica", 8.5)
    if kind == "front":
        subtitle = "TOP-LEFT BLOCK = ORIENTATION"
        side = "FRONT SHEET"
    else:
        subtitle = "TOP-LEFT BLOCK = ORIENTATION"
        side = "BACK SHEET - LONG EDGE FLIP" if flip == "long" else "BACK SHEET - SHORT EDGE FLIP"
    c.drawCentredString(cx, cy - 18 * mm, side)
    c.setFont("Helvetica", 7)
    c.drawCentredString(cx, cy - 22 * mm, subtitle)
    c.setFont("Helvetica", 8)
    c.drawCentredString(cx, py + 9 * mm, "CENTER CROSSHAIR")
    c.setFont("Helvetica-Bold", 9)
    c.drawString(px + 4 * mm, py + ph - 15 * mm, "TOP")
    c.drawString(px + 4 * mm, py + 11 * mm, "BOTTOM")
    c.restoreState()


def generate_calibration_pdf(
    settings_raw: dict[str, Any] | None, output_path: Path, *, deck_data: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Create a 4-page calibration test PDF.

    Pages: [front, back(long edge), front, back(short edge)].  Print single
    sided, then put a front page against the matching back page back-to-back
    (hold up to light): equal slot labels and aligned crosshairs mean the flip
    direction and offset are correct.
    """
    _, settings = _normalized_settings(settings_raw)
    layout = compute_layout(settings)
    if not layout.fits:
        raise PdfBlockedError(layout.errors or ["打印布局无效，无法生成校准测试页。"])

    output_path = Path(output_path)
    c = _new_canvas(output_path, layout, "Pokemon TCG Print Studio - Calibration Test Sheet")

    def draw_sheet(kind: str, flip: str | None) -> None:
        # Header inside the guaranteed top content margin.
        header = (
            "CALIBRATION TEST SHEET - FRONT"
            if kind == "front"
            else (
                "CALIBRATION TEST SHEET - BACK / LONG EDGE FLIP"
                if flip == "long"
                else "CALIBRATION TEST SHEET - BACK / SHORT EDGE FLIP"
            )
        )
        c.saveState()
        c.setFillColorRGB(0.1, 0.1, 0.1)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawCentredString(
            layout.paper_w_mm * mm / 2,
            (layout.paper_h_mm - max(2.5, layout.y0_mm / 2)) * mm,
            header,
        )
        c.setFont("Helvetica", 6.5)
        footer = (
            f"{layout.paper} {layout.paper_w_mm:g}x{layout.paper_h_mm:g} mm | card "
            f"{layout.card_w_mm:g}x{layout.card_h_mm:g} mm | grid {layout.cols}x{layout.rows} | "
            f"offset X {float(settings.get('offset_x_mm') or 0):+g} mm / Y {float(settings.get('offset_y_mm') or 0):+g} mm"
        )
        c.drawCentredString(layout.paper_w_mm * mm / 2, max(2.5, (layout.paper_h_mm - layout.y0_mm - layout.grid_h_mm) / 2) * mm, footer)
        c.restoreState()

        for index in range(layout.per_page):
            label = _test_card_label(index, layout.cols)
            if kind == "front":
                rect = slot_position(layout, index)
            else:
                rect = slot_position(
                    layout,
                    index,
                    mirror_x=(flip == "long"),
                    mirror_y=(flip == "short"),
                    offset_x_mm=float(settings.get("offset_x_mm") or 0.0),
                    offset_y_mm=float(settings.get("offset_y_mm") or 0.0),
                )
            _draw_test_card(c, layout, rect, kind=kind, slot_label=label, flip=flip)
        c.showPage()

    draw_sheet("front", None)
    draw_sheet("back", "long")
    draw_sheet("front", None)
    draw_sheet("back", "short")
    c.save()

    return {
        "pages": 4,
        "size_bytes": output_path.stat().st_size,
        "layout": layout.to_dict(),
        "flip": settings.get("flip"),
        "offset_x_mm": settings.get("offset_x_mm"),
        "offset_y_mm": settings.get("offset_y_mm"),
    }


__all__ = [
    "PdfError",
    "PdfBlockedError",
    "PdfLowResAckRequired",
    "PrintCard",
    "collect_print_cards",
    "preflight",
    "generate_pdf",
    "generate_calibration_pdf",
    "media_url_to_rel",
    "slot_position",
]
