"""Helpers to inspect generated PDFs with pypdf (geometry in millimetres)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from pypdf import PdfReader
from pypdf.generic import ContentStream

PT_PER_MM = 72.0 / 25.4


def pt_to_mm(value: float) -> float:
    return float(value) / PT_PER_MM


def mm_to_pt(value: float) -> float:
    return float(value) * PT_PER_MM


EXACT_IMAGE = (756, 1056)  # exact 63:88 aspect ratio, 304.8 DPI
EXACT_BACK = (1260, 1760)  # same aspect, distinguishable from front images


def add_image(
    env: SimpleNamespace,
    name: str,
    width: int = EXACT_IMAGE[0],
    height: int = EXACT_IMAGE[1],
    color: tuple[int, int, int] = (180, 40, 50),
    folder: str = "cards",
    fmt: str = "JPEG",
) -> dict:
    directory = env.data_dir / folder
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    Image.new("RGB", (width, height), color).save(path, fmt)
    return {
        "url": f"/media/{folder}/{name}",
        "width": width,
        "height": height,
        "rel": f"{folder}/{name}",
        "path": path,
    }


def make_item(
    item_id: int,
    name: str,
    copies: int,
    image: dict | None,
    *,
    status: str = "MATCHED",
    **overrides,
) -> dict:
    item = {
        "id": item_id,
        "name": name,
        "status": status,
        "quantity": copies,
        "print_quantity": copies,
        "effective_print_quantity": copies,
        "image_url": image["url"] if image else None,
        "image_width": image["width"] if image else None,
        "image_height": image["height"] if image else None,
    }
    item.update(overrides)
    return item


def make_deck(items: list[dict], **settings) -> dict:
    base = {
        "paper": "A4",
        "card_width_mm": 63.0,
        "card_height_mm": 88.0,
        "columns": 3,
        "gap_x_mm": 3.0,
        "gap_y_mm": 3.0,
        "margin_mm": 5.0,
        "cut_marks": True,
        "card_border": False,
        "duplex": False,
        "back_enabled": False,
        "flip": "long",
        "offset_x_mm": 0.0,
        "offset_y_mm": 0.0,
        "back_image": None,
    }
    base.update(settings)
    return {"settings": base, "items": items, "stats": {"warnings": []}}


def _image_dims_for_xobject(page, name: str) -> tuple[int, int] | None:
    resources = page.get("/Resources") or {}
    xobjects = resources.get("/XObject") or {}
    if name not in xobjects:
        return None
    obj = xobjects[name].get_object()
    if obj.get("/Subtype") == "/Image":
        return int(obj["/Width"]), int(obj["/Height"])
    try:
        inner = obj["/Resources"]["/XObject"]
    except Exception:
        return None
    for value in inner.values():
        image = value.get_object()
        if image.get("/Subtype") == "/Image":
            return int(image["/Width"]), int(image["/Height"])
    return None


def parse_page(page, reader: PdfReader) -> dict:
    """Extract page size, drawn image placements, stroked rects and line segments.

    All coordinates are millimetres in a TOP-LEFT origin (y grows downwards).
    """
    mb = page.mediabox
    page_w = pt_to_mm(float(mb.width))
    page_h = pt_to_mm(float(mb.height))

    content = ContentStream(page.get_contents(), reader)
    images: list[dict] = []
    rects: list[dict] = []
    lines: list[dict] = []

    ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack: list[tuple] = []
    points: list[tuple[float, float]] = []
    line_width: float | None = None

    def transform_point(x: float, y: float) -> tuple[float, float]:
        a, b, c, d, e, f = ctm
        return a * x + c * y + e, b * x + d * y + f

    # Graphics state stack also carries line width for completeness.
    lw_stack: list[float | None] = []

    for operands, operator in content.operations:
        op = operator.decode("latin-1") if isinstance(operator, bytes) else str(operator)
        if op == "q":
            stack.append(ctm)
            lw_stack.append(line_width)
        elif op == "Q":
            if stack:
                ctm = stack.pop()
            line_width = lw_stack.pop() if lw_stack else None
        elif op == "cm":
            a, b, c, d, e, f = (float(v) for v in operands)
            ctm = (a, b, c, d, e, f)
        elif op == "w":
            line_width = float(operands[0])
        elif op == "Do":
            name = str(operands[0])
            if _image_dims_for_xobject(page, name) is not None:
                a, b, c, d, e, f = ctm
                x = pt_to_mm(e)
                w = pt_to_mm(a)
                h = pt_to_mm(d)
                y_bottom = pt_to_mm(f)
                top = page_h - y_bottom - h
                dims = _image_dims_for_xobject(page, name)
                images.append(
                    {
                        "x": x,
                        "top": top,
                        "w": w,
                        "h": h,
                        "y_bottom": y_bottom,
                        "img_w": dims[0],
                        "img_h": dims[1],
                        "name": name,
                    }
                )
        elif op == "re":
            x, y, w, h = (float(v) for v in operands)
            # Rects are emitted in default user space (identity CTM).
            p1 = transform_point(x, y)
            a, b, c, d, _e, _f = ctm
            rw = abs(a) * w
            rh = abs(d) * h
            if c == 0 and b == 0:
                x_mm = pt_to_mm(p1[0])
                w_mm = pt_to_mm(rw)
                h_mm = pt_to_mm(rh)
                bottom = pt_to_mm(p1[1])
                rects.append(
                    {
                        "x": x_mm,
                        "top": page_h - bottom - h_mm,
                        "w": w_mm,
                        "h": h_mm,
                        "line_width": line_width,
                    }
                )
        elif op == "m":
            points = [transform_point(float(operands[0]), float(operands[1]))]
        elif op == "l":
            points.append(transform_point(float(operands[0]), float(operands[1])))
        elif op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
            if op in ("S", "s") and len(points) == 2:
                (x1, y1), (x2, y2) = points
                lines.append(
                    {
                        "x1": pt_to_mm(x1),
                        "y1": page_h - pt_to_mm(y1),
                        "x2": pt_to_mm(x2),
                        "y2": page_h - pt_to_mm(y2),
                        "line_width": line_width,
                    }
                )
            points = []

    text = ""
    try:
        text = page.extract_text() or ""
    except Exception:
        text = ""

    return {
        "width_mm": page_w,
        "height_mm": page_h,
        "images": images,
        "rects": rects,
        "lines": lines,
        "text": text,
    }


def parse_pdf(path: Path | str) -> list[dict]:
    reader = PdfReader(str(path))
    return [parse_page(page, reader) for page in reader.pages]


def image_centers(page_info: dict) -> list[tuple[float, float]]:
    return sorted(
        (round(im["x"], 3), round(im["top"], 3)) for im in page_info["images"]
    )


def point_in_rect_interior(px: float, py: float, rect: tuple[float, float, float, float]) -> bool:
    x, y, w, h = rect
    return x + 1e-6 < px < x + w - 1e-6 and y + 1e-6 < py < y + h - 1e-6


def segment_enters_rect_interior(seg: dict, rect: tuple[float, float, float, float]) -> bool:
    """Sample points along an axis-aligned segment and test rect interiors."""
    x, y, w, h = rect
    x1, y1, x2, y2 = seg["x1"], seg["y1"], seg["x2"], seg["y2"]
    steps = 40
    for i in range(steps + 1):
        px = x1 + (x2 - x1) * i / steps
        py = y1 + (y2 - y1) * i / steps
        if point_in_rect_interior(px, py, (x, y, w, h)):
            return True
    return False


@pytest.fixture
def pdf_env(tmp_path: Path) -> SimpleNamespace:
    data_dir = tmp_path / "data"
    (data_dir / "cards").mkdir(parents=True)
    (data_dir / "back").mkdir(parents=True)
    (data_dir / "uploads").mkdir(parents=True)
    return SimpleNamespace(data_dir=data_dir, tmp_path=tmp_path)
