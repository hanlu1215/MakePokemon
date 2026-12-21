from __future__ import annotations

import pytest

from app.layout import compute_layout, slot_position
from app.pdf_engine import (
    PdfBlockedError,
    PdfLowResAckRequired,
    generate_calibration_pdf,
    generate_pdf,
    media_url_to_rel,
    preflight,
)
from tests.pdf_helpers import (
    EXACT_BACK,
    EXACT_IMAGE,
    add_image,
    image_centers,
    make_deck,
    make_item,
    parse_pdf,
    segment_enters_rect_interior,
)

TOL = 0.02  # mm
MM = 25.4


def approx(a: float, b: float, tol: float = TOL) -> bool:
    return abs(a - b) <= tol


def _backdrop(env, name="back.jpg", width=EXACT_BACK[0], height=EXACT_BACK[1], **settings):
    back = add_image(env, name, width, height, color=(100, 100, 100), folder="back")
    return back, {**settings, "back_image": back["rel"]}


# --------------------------------------------------------------------- layout
def test_layout_a4_default_geometry():
    layout = compute_layout({})
    assert layout.fits
    assert (layout.paper_w_mm, layout.paper_h_mm) == (210.0, 297.0)
    assert (layout.cols, layout.rows, layout.per_page) == (3, 3, 9)
    assert approx(layout.grid_w_mm, 195.0) and approx(layout.grid_h_mm, 270.0)
    assert approx(layout.x0_mm, 7.5) and approx(layout.y0_mm, 13.5)
    assert approx(layout.paper_w_mm - layout.grid_w_mm, 15.0)
    assert approx(layout.paper_h_mm - layout.grid_h_mm, 27.0)
    assert layout.warnings == [] and layout.errors == []
    assert slot_position(layout, 0) == (7.5, 13.5, 63.0, 88.0)
    assert slot_position(layout, 4) == (73.5, 104.5, 63.0, 88.0)
    assert slot_position(layout, 8) == (139.5, 195.5, 63.0, 88.0)


def test_layout_a5_clamps_columns_and_letter_computes_rows():
    a5 = compute_layout({"paper": "A5"})
    assert a5.fits
    assert (a5.cols, a5.rows, a5.per_page) == (2, 2, 4)
    assert a5.columns_requested == 3
    assert any("自动调整" in w for w in a5.warnings)
    assert approx(a5.x0_mm, (148 - 129) / 2) and approx(a5.y0_mm, (210 - 179) / 2)

    letter = compute_layout({"paper": "Letter"})
    assert letter.fits
    assert (letter.paper_w_mm, letter.paper_h_mm) == (215.9, 279.4)
    # 3 rows (270 mm) do not fit in 269.4 mm usable height → 2 rows.
    assert (letter.cols, letter.rows, letter.per_page) == (3, 2, 6)


def test_layout_reports_impossible_settings():
    layout = compute_layout({"margin_mm": 100})
    assert not layout.fits
    assert layout.per_page == 0
    assert layout.errors

    layout = compute_layout({"card_width_mm": 150, "card_height_mm": 220, "margin_mm": 40})
    assert not layout.fits
    assert any("超出" in e for e in layout.errors)

    layout = compute_layout({"paper": "B5"})
    assert not layout.fits
    assert any("不支持的纸张" in e for e in layout.errors)


def test_layout_slot_mirroring_and_offsets():
    layout = compute_layout({})
    # Long-edge flip mirrors x.
    assert slot_position(layout, 0, mirror_x=True) == (139.5, 13.5, 63.0, 88.0)
    assert slot_position(layout, 2, mirror_x=True) == (7.5, 13.5, 63.0, 88.0)
    # Short-edge flip mirrors y.
    assert slot_position(layout, 0, mirror_y=True) == (7.5, 195.5, 63.0, 88.0)
    assert slot_position(layout, 6, mirror_y=True) == (7.5, 13.5, 63.0, 88.0)
    # Offsets shift right (+x) and down (+y_top).
    assert slot_position(layout, 0, mirror_x=True, offset_x_mm=1.5, offset_y_mm=-2.0) == (
        141.0, 11.5, 63.0, 88.0,
    )
    with pytest.raises(IndexError):
        slot_position(layout, 9)


# ------------------------------------------------------------------- one page
def test_one_card_pdf_uses_exact_mm_geometry(pdf_env):
    image = add_image(pdf_env, "latias.jpg")
    deck = make_deck([make_item(1, "Latias ex", 1, image)], card_border=True, cut_marks=True)
    out = pdf_env.tmp_path / "one.pdf"
    result = generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert result["pages"] == 1
    assert result["front_pages"] == 1 and result["back_pages"] == 0
    assert result["total_cards"] == 1
    assert out.is_file() and result["size_bytes"] == out.stat().st_size

    page = parse_pdf(out)[0]
    assert approx(page["width_mm"], 210.0) and approx(page["height_mm"], 297.0)
    assert len(page["images"]) == 1
    im = page["images"][0]
    assert approx(im["x"], 7.5) and approx(im["top"], 13.5)
    assert approx(im["w"], 63.0) and approx(im["h"], 88.0)  # actual PDF placement in mm
    assert (im["img_w"], im["img_h"]) == EXACT_IMAGE

    # Card border rectangle outlines the exact 63 × 88 mm slot.
    rects = [r for r in page["rects"] if approx(r["w"], 63.0) and approx(r["h"], 88.0)]
    assert len(rects) == 1
    rect = rects[0]
    assert approx(rect["x"], 7.5) and approx(rect["top"], 13.5)
    assert rect["line_width"] == pytest.approx(0.25)


def test_nine_cards_fill_exactly_one_a4_page(pdf_env):
    image = add_image(pdf_env, "card.jpg")
    deck = make_deck(
        [make_item(i + 1, f"Card {i + 1}", 1, image) for i in range(9)],
        cut_marks=False,
    )
    out = pdf_env.tmp_path / "nine.pdf"
    result = generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert result["pages"] == 1
    pages = parse_pdf(out)
    assert len(pages) == 1
    images = pages[0]["images"]
    assert len(images) == 9
    xs = sorted({round(im["x"], 3) for im in images})
    tops = sorted({round(im["top"], 3) for im in images})
    assert xs == [7.5, 73.5, 139.5]
    assert tops == [13.5, 104.5, 195.5]
    for im in images:
        assert approx(im["w"], 63.0) and approx(im["h"], 88.0)
    # Grid is centered: equal left/right and top/bottom margins.
    assert approx(min(im["x"] for im in images), 210.0 - max(im["x"] + im["w"] for im in images))
    assert approx(min(im["top"] for im in images), 297.0 - max(im["top"] + im["h"] for im in images))


def test_ten_cards_use_two_pages_and_twelfth_slot_starts_new_page(pdf_env):
    image = add_image(pdf_env, "card.jpg")
    items = [make_item(i + 1, f"Card {i + 1}", 1, image) for i in range(10)]
    deck = make_deck(items, cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"] and pre["front_pages"] == 2 and pre["pages"] == 2
    out = pdf_env.tmp_path / "ten.pdf"
    generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    pages = parse_pdf(out)
    assert len(pages) == 2
    assert len(pages[0]["images"]) == 9
    assert len(pages[1]["images"]) == 1
    assert image_centers(pages[1]) == [(7.5, 13.5)]


def test_sixty_cards_need_seven_a4_front_pages(pdf_env):
    images = [add_image(pdf_env, f"c{i}.jpg", color=(20 + i * 15, 80, 160)) for i in range(3)]
    items = [
        make_item(i + 1, f"Card {i + 1}", 5, images[i % 3]) for i in range(12)
    ]
    deck = make_deck(items, cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    assert pre["total_cards"] == 60
    assert pre["per_page"] == 9
    assert pre["front_pages"] == 7 and pre["back_pages"] == 0 and pre["pages"] == 7
    out = pdf_env.tmp_path / "sixty.pdf"
    result = generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert result["pages"] == 7
    pages = parse_pdf(out)
    counts = [len(p["images"]) for p in pages]
    assert counts == [9, 9, 9, 9, 9, 9, 6]
    assert sum(counts) == 60


def test_multiple_copies_of_same_card_are_printed_separately(pdf_env):
    image = add_image(pdf_env, "dreepy.jpg")
    deck = make_deck([make_item(1, "Dreepy", 3, image)], cut_marks=False)
    out = pdf_env.tmp_path / "copies.pdf"
    result = generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert result["total_cards"] == 3
    page = parse_pdf(out)[0]
    assert image_centers(page) == [(7.5, 13.5), (73.5, 13.5), (139.5, 13.5)]
    assert all((im["img_w"], im["img_h"]) == EXACT_IMAGE for im in page["images"])


# -------------------------------------------------------------- aspect / DPI
def test_image_aspect_ratio_is_preserved_never_stretched(pdf_env):
    square = add_image(pdf_env, "square.png", 1400, 1400, fmt="PNG")
    tall = add_image(pdf_env, "tall.png", 756, 2268, fmt="PNG")
    deck = make_deck(
        [make_item(1, "Square", 1, square), make_item(2, "Tall", 1, tall)],
        cut_marks=False,
    )
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    assert len(pre["aspect_warnings"]) == 2
    assert pre["low_res"] == []
    out = pdf_env.tmp_path / "aspect.pdf"
    generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    images = sorted(parse_pdf(out)[0]["images"], key=lambda im: im["x"])
    sq, tl = images

    # Square image: fits the 63 mm width, centered vertically inside 88 mm.
    assert approx(sq["w"], 63.0) and approx(sq["h"], 63.0)
    assert approx(sq["x"], 7.5) and approx(sq["top"], 13.5 + (88 - 63) / 2)
    assert approx(sq["w"] / sq["h"], 1.0, 0.001)

    # 1:3 tall image: fits the 88 mm height, centered horizontally inside 63 mm.
    expected_w = 88.0 / 3.0
    assert approx(tl["h"], 88.0) and approx(tl["w"], expected_w, 0.03)
    assert approx(tl["top"], 13.5)
    assert approx(tl["x"], 73.5 + (63 - expected_w) / 2, 0.03)
    assert approx(tl["w"] / tl["h"], 1.0 / 3.0, 0.001)
    # Both images stay inside their slots.
    assert sq["x"] >= 7.5 - TOL and sq["top"] >= 13.5 - TOL
    assert sq["x"] + sq["w"] <= 70.5 + TOL and sq["top"] + sq["h"] <= 101.5 + TOL
    assert tl["x"] >= 73.5 - TOL and tl["top"] >= 13.5 - TOL
    assert tl["x"] + tl["w"] <= 136.5 + TOL and tl["top"] + tl["h"] <= 101.5 + TOL


def test_standard_744x1039_image_is_accepted_as_300_dpi(pdf_env):
    image = add_image(pdf_env, "std.jpg", 744, 1039)
    deck = make_deck([make_item(1, "Latias ex", 1, image)], cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    assert pre["low_res"] == []
    assert pre["needs_low_res_ack"] is False
    out = pdf_env.tmp_path / "std.pdf"
    generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    im = parse_pdf(out)[0]["images"][0]
    # Aspect preserved; difference from 88 mm is ~0.02 mm (letterboxed).
    assert approx(im["w"], 63.0)
    assert 87.9 < im["h"] <= 88.0 + TOL
    assert im["x"] >= 7.5 - TOL and im["top"] >= 13.5 - TOL
    assert approx(im["w"] / im["h"], 744 / 1039, 0.001)


def test_official_733x1024_card_asset_is_accepted_within_tolerance(pdf_env):
    # Official card assets are 733×1024 (≈295.5 DPI at 63×88 mm), inside the
    # 2% tolerance below the 300 DPI target.
    image = add_image(pdf_env, "official.jpg", 733, 1024)
    deck = make_deck([make_item(1, "友好宝芬", 1, image)], cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    assert pre["low_res"] == []
    assert pre["needs_low_res_ack"] is False


def test_600x825_source_image_is_still_flagged_low_res(pdf_env):
    # PokeInvest 1600.jpg / older TCGdex-style sources are sometimes only
    # 600×825 (≈242 DPI) and must still trigger the low-resolution warning.
    image = add_image(pdf_env, "small-source.jpg", 600, 825)
    deck = make_deck([make_item(1, "小图卡", 1, image)], cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    assert pre["needs_low_res_ack"] is True
    assert 235.0 <= pre["low_res"][0]["dpi"] <= 243.0


def test_low_resolution_image_requires_explicit_ack(pdf_env):
    low = add_image(pdf_env, "low.jpg", 378, 528)  # 63:88 aspect, ~152 DPI
    deck = make_deck([make_item(1, "Low Res Card", 1, low)], cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"] is True
    assert pre["needs_low_res_ack"] is True
    assert len(pre["low_res"]) == 1
    entry = pre["low_res"][0]
    assert entry["name"] == "Low Res Card"
    assert 150 <= entry["dpi"] <= 155
    assert any("分辨率偏低" in w for w in pre["warnings"])

    out = pdf_env.tmp_path / "blocked.pdf"
    with pytest.raises(PdfLowResAckRequired) as excinfo:
        generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert excinfo.value.preflight["needs_low_res_ack"] is True
    assert not out.exists(), "PDF must not be written before the user acknowledges"

    result = generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir, allow_low_res=True)
    assert out.exists()
    assert result["low_res_acknowledged"] is True
    assert result["pages"] == 1
    assert result["size_bytes"] > 0


# ----------------------------------------------------------- crop marks/border
def test_crop_marks_are_thin_optional_and_never_touch_card_faces(pdf_env):
    image = add_image(pdf_env, "card.jpg")
    items = [make_item(i + 1, f"Card {i + 1}", 1, image) for i in range(9)]

    off = pdf_env.tmp_path / "marks_off.pdf"
    generate_pdf(make_deck(items, cut_marks=False), "front", off, data_dir=pdf_env.data_dir)
    page_off = parse_pdf(off)[0]
    assert page_off["lines"] == []
    assert page_off["rects"] == []

    on = pdf_env.tmp_path / "marks_on.pdf"
    generate_pdf(make_deck(items, cut_marks=True), "front", on, data_dir=pdf_env.data_dir)
    page_on = parse_pdf(on)[0]
    lines = page_on["lines"]
    assert len(lines) > 0
    assert all(line["line_width"] == pytest.approx(0.25) for line in lines)

    layout = compute_layout({})
    card_rects = [slot_position(layout, i) for i in range(9)]
    for seg in lines:
        for rect in card_rects:
            assert not segment_enters_rect_interior(seg, rect), f"crop mark {seg} overlaps card {rect}"
        # Marks stay on the paper.
        for px, py in ((seg["x1"], seg["y1"]), (seg["x2"], seg["y2"])):
            assert -0.01 <= px <= 210.01 and -0.01 <= py <= 297.01

    # Zero gap: interior ticks would cover a neighbouring card, so they must be skipped.
    tight = pdf_env.tmp_path / "marks_tight.pdf"
    deck_tight = make_deck(items, cut_marks=True, gap_x_mm=0.0, gap_y_mm=0.0)
    generate_pdf(deck_tight, "front", tight, data_dir=pdf_env.data_dir)
    page_tight = parse_pdf(tight)[0]
    tight_layout = compute_layout({"gap_x_mm": 0.0, "gap_y_mm": 0.0})
    tight_rects = [slot_position(tight_layout, i) for i in range(9)]
    assert len(page_tight["lines"]) > 0
    assert len(page_tight["lines"]) < len(lines)
    for seg in page_tight["lines"]:
        for rect in tight_rects:
            assert not segment_enters_rect_interior(seg, rect)


def test_card_border_toggle_draws_slot_outline_only_when_enabled(pdf_env):
    image = add_image(pdf_env, "card.jpg")
    items = [make_item(i + 1, f"Card {i + 1}", 1, image) for i in range(3)]
    off = pdf_env.tmp_path / "border_off.pdf"
    generate_pdf(make_deck(items, cut_marks=False, card_border=False), "front", off, data_dir=pdf_env.data_dir)
    assert parse_pdf(off)[0]["rects"] == []

    on = pdf_env.tmp_path / "border_on.pdf"
    generate_pdf(make_deck(items, cut_marks=False, card_border=True), "front", on, data_dir=pdf_env.data_dir)
    rects = [r for r in parse_pdf(on)[0]["rects"] if approx(r["w"], 63.0) and approx(r["h"], 88.0)]
    assert len(rects) == 3
    assert [(round(r["x"], 3), round(r["top"], 3)) for r in rects] == [
        (7.5, 13.5), (73.5, 13.5), (139.5, 13.5),
    ]
    assert all(r["line_width"] == pytest.approx(0.25) for r in rects)


# ------------------------------------------------------------- blocking rules
def test_unresolved_cards_block_export_and_are_named(pdf_env):
    good = add_image(pdf_env, "good.jpg")
    items = [
        make_item(1, "Latias ex", 1, good),
        make_item(2, "Ambiguous Card", 1, good, status="AMBIGUOUS"),
        make_item(3, "Missing Card", 2, None, status="NOT_FOUND"),
    ]
    deck = make_deck(items, cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"] is False
    joined = " ".join(pre["errors"])
    assert "Ambiguous Card" in joined and "Missing Card" in joined
    out = pdf_env.tmp_path / "blocked_unresolved.pdf"
    with pytest.raises(PdfBlockedError) as excinfo:
        generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert any("Ambiguous Card" in e for e in excinfo.value.errors)
    assert not out.exists()


def test_unresolved_item_excluded_from_print_does_not_block(pdf_env):
    good = add_image(pdf_env, "good.jpg")
    items = [
        make_item(1, "Good", 1, good),
        make_item(2, "Excluded Ambiguous", 0, None, status="AMBIGUOUS", quantity=2),
    ]
    deck = make_deck(items, cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"] is True and pre["total_cards"] == 1 and pre["front_pages"] == 1


def test_matched_card_without_image_file_blocks_export(pdf_env):
    items = [make_item(1, "No Image", 1, None)]
    pre = preflight(make_deck(items), "front", data_dir=pdf_env.data_dir)
    assert pre["ok"] is False
    assert any("缺少可用的卡牌图片" in e for e in pre["errors"])

    fake = {"url": "/media/cards/does_not_exist.jpg", "width": 756, "height": 1056}
    pre2 = preflight(make_deck([make_item(2, "Ghost", 1, fake)]), "front", data_dir=pdf_env.data_dir)
    assert pre2["ok"] is False
    assert any("Ghost" in e for e in pre2["errors"])


def test_skipped_items_are_not_printed_and_all_skipped_is_an_error(pdf_env):
    good = add_image(pdf_env, "good.jpg")
    deck = make_deck(
        [
            make_item(1, "Printed", 1, good),
            make_item(2, "Skipped", 3, good, status="SKIPPED", effective_print_quantity=3, print_quantity=3),
        ],
        cut_marks=False,
    )
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"] is True
    assert pre["total_cards"] == 1
    out = pdf_env.tmp_path / "skip.pdf"
    generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert len(parse_pdf(out)[0]["images"]) == 1

    only_skipped = make_deck(
        [make_item(1, "Skipped", 3, good, status="SKIPPED", effective_print_quantity=0, print_quantity=0)]
    )
    pre2 = preflight(only_skipped, "front", data_dir=pdf_env.data_dir)
    assert pre2["ok"] is False
    assert any("没有需要打印的卡牌" in e for e in pre2["errors"])


def test_manual_uploaded_image_is_used(pdf_env):
    manual = add_image(pdf_env, "manual_x.jpg", folder="uploads", color=(30, 160, 70))
    deck = make_deck(
        [make_item(1, "Manual Card", 1, manual, status="MANUAL", image_url="/media/uploads/manual_x.jpg")],
        cut_marks=False,
    )
    out = pdf_env.tmp_path / "manual.pdf"
    result = generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    assert result["pages"] == 1
    im = parse_pdf(out)[0]["images"][0]
    assert approx(im["w"], 63.0) and approx(im["h"], 88.0)
    assert (im["img_w"], im["img_h"]) == EXACT_IMAGE


# -------------------------------------------------------------------- duplex
def test_duplex_long_edge_interleaves_and_mirrors_horizontally(pdf_env):
    front_img = add_image(pdf_env, "front.jpg", *EXACT_IMAGE, color=(190, 40, 50))
    back, extra = _backdrop(pdf_env, flip="long")
    items = [make_item(i + 1, f"Card {i + 1}", 1, front_img) for i in range(10)]
    deck = make_deck(items, duplex=True, back_enabled=True, cut_marks=False, **extra)
    pre = preflight(deck, "both", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    assert pre["duplex_active"] is True
    assert (pre["front_pages"], pre["back_pages"], pre["pages"]) == (2, 2, 4)

    out = pdf_env.tmp_path / "duplex_long.pdf"
    result = generate_pdf(deck, "both", out, data_dir=pdf_env.data_dir)
    assert (result["pages"], result["front_pages"], result["back_pages"]) == (4, 2, 2)
    pages = parse_pdf(out)
    assert len(pages) == 4
    assert [len(p["images"]) for p in pages] == [9, 9, 1, 1]

    # Pages 1 & 3 are fronts (756×1056), pages 2 & 4 are backs (1260×1760).
    for page in (pages[0], pages[2]):
        assert all((im["img_w"], im["img_h"]) == EXACT_IMAGE for im in page["images"])
    for page in (pages[1], pages[3]):
        assert all((im["img_w"], im["img_h"]) == EXACT_BACK for im in page["images"])
        assert all(approx(im["w"], 63.0) and approx(im["h"], 88.0) for im in page["images"])

    # Back of page 1: x mirrored, row positions unchanged.
    front_centers = image_centers(pages[0])
    back_centers = image_centers(pages[1])
    assert back_centers == sorted(
        (round(210.0 - x - 63.0, 3), top) for x, top in front_centers
    )
    # Partial last page: the single card sits in slot 0 on the front, mirrored
    # to the top-right slot on its back — proving horizontal (long-edge) mirroring.
    assert image_centers(pages[2]) == [(7.5, 13.5)]
    assert image_centers(pages[3]) == [(139.5, 13.5)]


def test_duplex_short_edge_mirrors_vertically(pdf_env):
    front_img = add_image(pdf_env, "front.jpg")
    _, extra = _backdrop(pdf_env, flip="short")
    items = [make_item(i + 1, f"Card {i + 1}", 1, front_img) for i in range(4)]
    deck = make_deck(items, duplex=True, back_enabled=True, cut_marks=False, **extra)
    out = pdf_env.tmp_path / "duplex_short.pdf"
    generate_pdf(deck, "both", out, data_dir=pdf_env.data_dir)
    pages = parse_pdf(out)
    assert len(pages) == 2
    front_centers = image_centers(pages[0])
    back_centers = image_centers(pages[1])
    assert back_centers == sorted(
        (x, round(297.0 - top - 88.0, 3)) for x, top in front_centers
    )
    # Top row on the front becomes the bottom row on the back; columns stay put.
    assert (7.5, 195.5) in back_centers and (7.5, 13.5) not in back_centers
    assert (7.5, 13.5) in front_centers and (7.5, 195.5) not in front_centers
    assert {round(x, 3) for x, _ in back_centers} == {7.5, 73.5, 139.5}


def test_duplex_calibration_offsets_apply_only_to_backs(pdf_env):
    front_img = add_image(pdf_env, "front.jpg")
    _, extra = _backdrop(pdf_env, flip="long")
    items = [make_item(1, "Card 1", 1, front_img)]
    deck = make_deck(
        items, duplex=True, back_enabled=True, cut_marks=False,
        offset_x_mm=1.5, offset_y_mm=-2.0, **extra,
    )
    pre = preflight(deck, "both", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    out = pdf_env.tmp_path / "duplex_offset.pdf"
    generate_pdf(deck, "both", out, data_dir=pdf_env.data_dir)
    pages = parse_pdf(out)
    front = pages[0]["images"][0]
    back = pages[1]["images"][0]
    assert approx(front["x"], 7.5) and approx(front["top"], 13.5)
    assert approx(back["x"], 139.5 + 1.5) and approx(back["top"], 13.5 - 2.0)


def test_front_only_and_back_only_exports(pdf_env):
    front_img = add_image(pdf_env, "front.jpg")
    _, extra = _backdrop(pdf_env, flip="long")
    items = [make_item(i + 1, f"Card {i + 1}", 1, front_img) for i in range(10)]
    deck = make_deck(items, duplex=True, back_enabled=True, cut_marks=False, **extra)

    pre_front = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert (pre_front["pages"], pre_front["front_pages"], pre_front["back_pages"]) == (2, 2, 0) or (
        pre_front["pages"] == 2 and pre_front["back_pages"] == 2
    )
    assert pre_front["pages"] == 2
    front_out = pdf_env.tmp_path / "only_front.pdf"
    res_front = generate_pdf(deck, "front", front_out, data_dir=pdf_env.data_dir)
    assert (res_front["pages"], res_front["front_pages"], res_front["back_pages"]) == (2, 2, 0)
    front_pages = parse_pdf(front_out)
    assert len(front_pages) == 2
    assert all((im["img_w"], im["img_h"]) == EXACT_IMAGE for p in front_pages for im in p["images"])

    pre_back = preflight(deck, "back", data_dir=pdf_env.data_dir)
    assert pre_back["ok"] and pre_back["pages"] == 2
    back_out = pdf_env.tmp_path / "only_back.pdf"
    res_back = generate_pdf(deck, "back", back_out, data_dir=pdf_env.data_dir)
    assert res_back["pages"] == 2 and res_back["front_pages"] == 0 and res_back["back_pages"] == 2
    back_pages = parse_pdf(back_out)
    assert len(back_pages) == 2
    assert [len(p["images"]) for p in back_pages] == [9, 1]
    assert image_centers(back_pages[0])[0] == (7.5, 13.5)  # bottom-left mirrored
    assert image_centers(back_pages[1]) == [(139.5, 13.5)]
    assert all((im["img_w"], im["img_h"]) == EXACT_BACK for p in back_pages for im in p["images"])


def test_single_sided_export_ignores_back_even_if_back_enabled(pdf_env):
    front_img = add_image(pdf_env, "front.jpg")
    _, extra = _backdrop(pdf_env)
    items = [make_item(i + 1, f"Card {i + 1}", 1, front_img) for i in range(10)]
    deck = make_deck(items, duplex=False, back_enabled=True, cut_marks=False, **extra)
    pre = preflight(deck, "both", data_dir=pdf_env.data_dir)
    assert pre["ok"] and pre["duplex_active"] is False
    assert (pre["front_pages"], pre["back_pages"], pre["pages"]) == (2, 0, 2)
    out = pdf_env.tmp_path / "single_sided.pdf"
    res = generate_pdf(deck, "both", out, data_dir=pdf_env.data_dir)
    assert res["pages"] == 2 and res["back_pages"] == 0
    pages = parse_pdf(out)
    assert len(pages) == 2
    assert all((im["img_w"], im["img_h"]) == EXACT_IMAGE for p in pages for im in p["images"])


def test_duplex_requires_back_image_and_back_enabled_switch(pdf_env):
    front_img = add_image(pdf_env, "front.jpg")
    items = [make_item(1, "Card 1", 1, front_img)]
    # Duplex on, no back image at all.
    deck = make_deck(items, duplex=True, back_enabled=True, back_image=None)
    pre = preflight(deck, "both", data_dir=pdf_env.data_dir)
    assert pre["ok"] is False
    assert any("尚未上传卡背图片" in e for e in pre["errors"])
    with pytest.raises(PdfBlockedError):
        generate_pdf(deck, "both", pdf_env.tmp_path / "x.pdf", data_dir=pdf_env.data_dir)

    # Duplex on, back_enabled off.
    _, extra = _backdrop(pdf_env)
    deck2 = make_deck(items, duplex=True, back_enabled=False, **extra)
    pre2 = preflight(deck2, "both", data_dir=pdf_env.data_dir)
    assert pre2["ok"] is False
    assert any("卡背图" in e for e in pre2["errors"])

    # Back-only export without back_enabled is blocked.
    deck3 = make_deck(items, duplex=False, back_enabled=False, **extra)
    pre3 = preflight(deck3, "back", data_dir=pdf_env.data_dir)
    assert pre3["ok"] is False
    assert any("未启用卡背图" in e for e in pre3["errors"])

    # Back-only export works with duplex off but back_enabled on.
    deck4 = make_deck(items, duplex=False, back_enabled=True, **extra)
    pre4 = preflight(deck4, "back", data_dir=pdf_env.data_dir)
    assert pre4["ok"] is True and pre4["pages"] == 1
    out = pdf_env.tmp_path / "back_only_single.pdf"
    generate_pdf(deck4, "back", out, data_dir=pdf_env.data_dir)
    p = parse_pdf(out)[0]
    assert len(p["images"]) == 1
    assert (p["images"][0]["img_w"], p["images"][0]["img_h"]) == EXACT_BACK


def test_back_image_missing_file_or_low_res(pdf_env):
    front_img = add_image(pdf_env, "front.jpg")
    items = [make_item(1, "Card 1", 1, front_img)]
    deck = make_deck(
        items, duplex=True, back_enabled=True, back_image="back/ghost.jpg"
    )
    pre = preflight(deck, "both", data_dir=pdf_env.data_dir)
    assert pre["ok"] is False
    assert any("卡背图片文件不存在" in e for e in pre["errors"])

    _, extra = _backdrop(pdf_env, name="low_back.jpg", width=378, height=528)
    deck2 = make_deck(items, duplex=True, back_enabled=True, **extra)
    pre2 = preflight(deck2, "both", data_dir=pdf_env.data_dir)
    assert pre2["ok"] is True
    assert pre2["needs_low_res_ack"] is True
    assert any(entry["name"] == "卡背图片" for entry in pre2["low_res"])
    with pytest.raises(PdfLowResAckRequired):
        generate_pdf(deck2, "both", pdf_env.tmp_path / "lb.pdf", data_dir=pdf_env.data_dir)


# ----------------------------------------------------------- paper / custom
def test_a5_auto_layout_generates_expected_pdf_geometry(pdf_env):
    image = add_image(pdf_env, "card.jpg")
    items = [make_item(i + 1, f"Card {i + 1}", 1, image) for i in range(9)]
    deck = make_deck(items, paper="A5", cut_marks=False)
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    assert pre["ok"]
    assert (pre["layout"]["cols"], pre["layout"]["rows"], pre["layout"]["per_page"]) == (2, 2, 4)
    assert pre["front_pages"] == 3
    out = pdf_env.tmp_path / "a5.pdf"
    generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    pages = parse_pdf(out)
    assert len(pages) == 3
    for page in pages:
        assert approx(page["width_mm"], 148.0) and approx(page["height_mm"], 210.0)
    assert [len(p["images"]) for p in pages] == [4, 4, 1]
    assert image_centers(pages[0]) == sorted([(9.5, 15.5), (75.5, 15.5), (9.5, 106.5), (75.5, 106.5)])
    for im in pages[0]["images"]:
        assert approx(im["w"], 63.0) and approx(im["h"], 88.0)
    assert image_centers(pages[2]) == [(9.5, 15.5)]


def test_custom_card_size_and_gap_places_cards_accurately(pdf_env):
    image = add_image(pdf_env, "card.jpg")
    items = [make_item(i + 1, f"Card {i + 1}", 1, image) for i in range(4)]
    deck = make_deck(
        items, card_width_mm=60.0, card_height_mm=85.0, columns=3,
        gap_x_mm=4.0, gap_y_mm=5.0, cut_marks=False,
    )
    pre = preflight(deck, "front", data_dir=pdf_env.data_dir)
    layout = pre["layout"]
    assert layout["fits"]
    # grid: 3*60 + 2*4 = 188 → x0 = 11; 3 rows: 3*85+2*5=265 ≤ 267 (rows=3)
    assert (layout["cols"], layout["rows"]) == (3, 3)
    assert approx(layout["x0_mm"], 11.0) and approx(layout["y0_mm"], 16.0)
    out = pdf_env.tmp_path / "custom.pdf"
    generate_pdf(deck, "front", out, data_dir=pdf_env.data_dir)
    images = parse_pdf(out)[0]["images"]
    assert len(images) == 4
    # Slots: x = 11, 75, 139; row 1 top = 16; row 2 top = 16 + 85 + 5 = 106.
    # The 63:88 image is fitted into the 60×85 slot: width 60, height 83.8095,
    # centered vertically → image top is 0.595 mm below the slot top.
    inner_top_offset = (85.0 - 60.0 * 1056 / 756) / 2.0
    expected = [
        (11.0, 16.0 + inner_top_offset),
        (75.0, 16.0 + inner_top_offset),
        (139.0, 16.0 + inner_top_offset),
        (11.0, 106.0 + inner_top_offset),
    ]
    assert len(images) == 4
    for im, (ex, etop) in zip(images, expected):
        assert approx(im["x"], ex) and approx(im["top"], etop)
        assert approx(im["w"], 60.0) and approx(im["h"], 60.0 * 1056 / 756, 0.03)
        assert approx(im["w"] / im["h"], 756 / 1056, 0.001)
        assert im["top"] >= etop - 0.6 - TOL


def test_media_url_to_rel_validation():
    assert media_url_to_rel("/media/cards/a.jpg") == "cards/a.jpg"
    assert media_url_to_rel("/media/uploads/manual_1.jpg") == "uploads/manual_1.jpg"
    assert media_url_to_rel("/media/back/b.jpg") == "back/b.jpg"
    assert media_url_to_rel("/media/cards/../pokeprint.db") is None
    assert media_url_to_rel("/media/decks/x.json") is None
    assert media_url_to_rel("https://evil.example/a.jpg") is None
    assert media_url_to_rel(None) is None


# --------------------------------------------------------------- calibration
def test_calibration_pdf_has_four_pages_and_both_flip_patterns(pdf_env):
    settings = {
        "paper": "A4", "columns": 3, "flip": "long",
        "offset_x_mm": 1.0, "offset_y_mm": -0.5,
    }
    out = pdf_env.tmp_path / "calibration.pdf"
    result = generate_calibration_pdf(settings, out)
    assert result["pages"] == 4
    pages = parse_pdf(out)
    assert len(pages) == 4
    for page in pages:
        assert approx(page["width_mm"], 210.0) and approx(page["height_mm"], 297.0)
        assert page["images"] == []  # vector-only test pattern

    assert "FRONT" in pages[0]["text"] and "CALIBRATION" in pages[0]["text"]
    assert "BACK" in pages[1]["text"] and "LONG EDGE" in pages[1]["text"]
    assert "FRONT" in pages[2]["text"]
    assert "BACK" in pages[3]["text"] and "SHORT EDGE" in pages[3]["text"]
    for page in pages:
        assert "A1" in page["text"] and "B1" in page["text"] and "C3" in page["text"]

    def card_rects(page):
        return sorted(
            (round(r["x"], 3), round(r["top"], 3))
            for r in page["rects"]
            if approx(r["w"], 63.0) and approx(r["h"], 88.0)
        )

    # Front sheet: plain grid.
    assert card_rects(pages[0]) == sorted(
        (x, y) for y in (13.5, 104.5, 195.5) for x in (7.5, 73.5, 139.5)
    )
    # Back sheet for long-edge flip: x mirrored + offset (1.0, -0.5).
    expected_long = sorted(
        (round(210.0 - x - 63.0 + 1.0, 3), round(y - 0.5, 3))
        for y in (13.5, 104.5, 195.5)
        for x in (7.5, 73.5, 139.5)
    )
    assert card_rects(pages[1]) == expected_long
    # Back sheet for short-edge flip: y mirrored + offset (1.0, -0.5).
    expected_short = sorted(
        (round(x + 1.0, 3), round(297.0 - y - 88.0 - 0.5, 3))
        for y in (13.5, 104.5, 195.5)
        for x in (7.5, 73.5, 139.5)
    )
    assert card_rects(pages[3]) == expected_short


def test_calibration_pdf_respects_layout_and_rejects_invalid_layout(pdf_env):
    out = pdf_env.tmp_path / "cal_a5.pdf"
    generate_calibration_pdf({"paper": "A5"}, out)
    pages = parse_pdf(out)
    assert len(pages) == 4
    for page in pages:
        assert approx(page["width_mm"], 148.0) and approx(page["height_mm"], 210.0)

    with pytest.raises(PdfBlockedError):
        generate_calibration_pdf(
            {"card_width_mm": 120.0, "card_height_mm": 220.0, "margin_mm": 60.0},
            pdf_env.tmp_path / "bad.pdf",
        )
