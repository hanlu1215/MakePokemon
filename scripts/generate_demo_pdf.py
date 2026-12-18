"""Generate sample PDFs with the real PDF engine (no network or API keys needed).

Creates synthetic sample artwork in a temporary folder, then writes:

* examples/sample_A4_3x3_front.pdf     — 1 A4 page, 9 cards, 63 × 88 mm, cut marks
* examples/sample_duplex_long_edge.pdf  — 10 cards + backs, interleaved (4 pages)
* examples/sample_calibration.pdf       — 4-page duplex calibration test sheet

Usage:  python scripts/generate_demo_pdf.py
"""
from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from app.pdf_engine import generate_calibration_pdf, generate_pdf, preflight  # noqa: E402

CARD_W, CARD_H = 756, 1056  # exact 63:88 aspect ratio → 304.8 DPI at 63 × 88 mm
BACK_W, BACK_H = 1260, 1760
PALETTE = [
    ((34, 66, 150), (96, 160, 225)),
    ((120, 36, 70), (232, 120, 96)),
    ((24, 100, 86), (126, 206, 156)),
    ((112, 72, 22), (240, 180, 70)),
    ((58, 44, 128), (160, 130, 236)),
    ((110, 34, 40), (232, 100, 100)),
]


def _make_card(color1, color2, label: str, width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height), color1)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(int(color1[i] * (1 - t) + color2[i] * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)
    pad = int(width * 0.03)
    draw.rounded_rectangle(
        [pad, pad, width - pad, height - pad], radius=int(width * 0.045),
        outline=(250, 232, 160), width=max(6, width // 55),
    )
    box = [int(width * 0.09), int(height * 0.09), int(width * 0.91), int(height * 0.4)]
    draw.rounded_rectangle(box, radius=int(width * 0.03), fill=(250, 250, 253))
    draw.text((box[0] + int(width * 0.04), box[1] + int(height * 0.035)), label[:26], fill=(26, 32, 50))
    draw.text((box[0] + int(width * 0.04), box[1] + int(height * 0.09)), "SYNTHETIC SAMPLE ART", fill=(96, 102, 126))
    cx, cy, r = width // 2, int(height * 0.6), int(width * 0.15)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 247, 226), outline=(50, 56, 82), width=max(5, width // 80))
    draw.rectangle([int(width * 0.16), int(height * 0.8), int(width * 0.84), int(height * 0.87)], fill=(250, 250, 253))
    draw.text((int(width * 0.19), int(height * 0.82)), "SAMPLE · NOT FOR SALE", fill=(50, 56, 82))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()


def _item(item_id: int, name: str, image_url: str) -> dict:
    return {
        "id": item_id, "name": name, "status": "MATCHED",
        "quantity": 1, "print_quantity": 1, "effective_print_quantity": 1,
        "image_url": image_url, "image_width": CARD_W, "image_height": CARD_H,
    }


def main() -> int:
    out_dir = ROOT / "examples"
    out_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pokeprint_demo_") as tmp:
        data_dir = Path(tmp)
        (data_dir / "cards").mkdir(parents=True)
        (data_dir / "back").mkdir(parents=True)
        urls = []
        for index, (c1, c2) in enumerate(PALETTE):
            filename = f"sample_{index + 1}.jpg"
            (data_dir / "cards" / filename).write_bytes(
                _make_card(c1, c2, f"SAMPLE CARD {index + 1}", CARD_W, CARD_H)
            )
            urls.append(f"/media/cards/{filename}")
        (data_dir / "back" / "back.jpg").write_bytes(
            _make_card((28, 34, 72), (68, 58, 138), "SAMPLE CARD BACK", BACK_W, BACK_H)
        )

        base_settings = {
            "paper": "A4", "card_width_mm": 63.0, "card_height_mm": 88.0, "columns": 3,
            "gap_x_mm": 3.0, "gap_y_mm": 3.0, "margin_mm": 5.0,
            "cut_marks": True, "card_border": False,
        }

        # 1) Single A4 front page with 9 cards.
        front_items = [_item(i + 1, f"Sample Card {i + 1}", urls[i % len(urls)]) for i in range(9)]
        deck_front = {"settings": dict(base_settings), "items": front_items, "stats": {"warnings": []}}
        out_front = out_dir / "sample_A4_3x3_front.pdf"
        result = generate_pdf(deck_front, "front", out_front, data_dir=data_dir, allow_low_res=True)
        pre = preflight(deck_front, "front", data_dir=data_dir)
        assert result["pages"] == 1 and pre["layout"]["per_page"] == 9
        print(f"[OK] {out_front.relative_to(ROOT)} — {result['pages']} page, {result['size_bytes']} bytes")

        # 2) 10-card duplex sample (long-edge flip, interleaved fronts/backs → 4 pages).
        duplex_items = [_item(i + 1, f"Sample Card {i + 1}", urls[i % len(urls)]) for i in range(10)]
        deck_duplex = {
            "settings": {
                **base_settings, "duplex": True, "back_enabled": True,
                "back_image": "back/back.jpg", "flip": "long",
                "offset_x_mm": 0.0, "offset_y_mm": 0.0,
            },
            "items": duplex_items,
            "stats": {"warnings": []},
        }
        out_duplex = out_dir / "sample_duplex_long_edge.pdf"
        result = generate_pdf(deck_duplex, "both", out_duplex, data_dir=data_dir, allow_low_res=True)
        assert result["pages"] == 4 and result["front_pages"] == 2 and result["back_pages"] == 2
        print(
            f"[OK] {out_duplex.relative_to(ROOT)} — {result['pages']} pages "
            f"(front {result['front_pages']} / back {result['back_pages']}), {result['size_bytes']} bytes"
        )

        # 3) Calibration test sheet (front / long-edge back / front / short-edge back).
        out_cal = out_dir / "sample_calibration.pdf"
        cal = generate_calibration_pdf(deck_duplex["settings"], out_cal, deck_data=deck_duplex)
        assert cal["pages"] == 4
        print(f"[OK] {out_cal.relative_to(ROOT)} — {cal['pages']} pages, {cal['size_bytes']} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
