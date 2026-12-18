from __future__ import annotations

import io
import json
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.db import Database
from app.main import create_app
from app.matching_utils import name_similarity, normalize_code, normalize_name, normalize_number
from app.providers.base import CardData, CardDataProvider, CardQuery
from app.providers.service import CardService
from tests.conftest import make_image_bytes

FLOW_TEXT = """Pokémon: 8
4 Dreepy PRE 71
1 Latias ex SSP 76
1 Budew PRE 4
1 Name Only
1 Mystery Card XYZ 999

Trainer: 1
1 Low Res LOW 1
"""

TEN_DREEPY_TEXT = "10 Dreepy PRE 71\n"


def card(
    card_id: str,
    name: str,
    code: str,
    number: str,
    image: str,
    *,
    set_name: str = "Test Set",
    language: str = "English",
    language_code: str = "EN",
    supertype: str = "Pokémon",
) -> CardData:
    return CardData(
        card_id=card_id,
        name=name,
        set_id=f"set-{code.lower()}",
        set_name=set_name,
        set_code=code,
        card_number=number,
        language=language,
        language_code=language_code,
        image_small=image,
        image_large=image,
        supertype=supertype,
        source="fake",
    )


IMG = "https://images.test"
DREEPY = card("sv8pt5-71", "Dreepy", "PRE", "71", f"{IMG}/dreepy.jpg", set_name="Prismatic Evolutions")
LATIAS_EN = card("lat-en", "Latias ex", "SSP", "76", f"{IMG}/lat_en.jpg", set_name="Surging Sparks")
LATIAS_JA = card(
    "lat-ja", "ラティアスex", "SSP", "76", f"{IMG}/lat_ja.jpg",
    set_name="Surging Sparks", language="Japanese", language_code="JA",
)
BUDEW = card("sv8pt5-4", "Budew", "PRE", "4", f"{IMG}/missing.jpg", set_name="Prismatic Evolutions")
NAME_ONLY = card("nameonly-1", "Name Only", "TST", "1", f"{IMG}/nameonly.jpg")
LOW_RES = card("low-1", "Low Res", "LOW", "1", f"{IMG}/low.jpg", supertype="Trainer")
BUDDY_POFFIN = card("sv5-144", "Buddy-Buddy Poffin", "TEF", "144", f"{IMG}/buddy.jpg", set_name="Temporal Forces", supertype="Trainer")
ALL_CARDS = [DREEPY, LATIAS_EN, LATIAS_JA, BUDEW, NAME_ONLY, LOW_RES, BUDDY_POFFIN]


class FakeProvider(CardDataProvider):
    name = "fake"
    label = "Fake Provider"
    online = True

    def __init__(self, cards: list[CardData]):
        self.cards = list(cards)
        self.calls: list[CardQuery] = []

    def is_configured(self) -> bool:
        return True

    def search(self, query: CardQuery) -> list[CardData]:
        self.calls.append(query)
        # Convenience for search tests: "Latias" (name only) returns two languages.
        if (query.name or "").strip().lower() == "latias" and not query.set_code and not query.number:
            return [LATIAS_EN, LATIAS_JA]
        result = []
        for c in self.cards:
            if query.set_code and normalize_code(c.set_code) != normalize_code(query.set_code):
                continue
            if query.number and normalize_number(c.card_number) != normalize_number(query.number):
                continue
            if query.set_name and normalize_name(query.set_name) not in normalize_name(c.set_name):
                continue
            if query.name and name_similarity(c.name, query.name) < 0.8:
                continue
            result.append(c)
        return result


class ImageServer:
    def __init__(self, payloads: dict[str, bytes | int]):
        self.payloads = payloads
        self.urls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.urls.append(url)
        name = url.rsplit("/", 1)[-1]
        outcome = self.payloads.get(name, 404)
        if isinstance(outcome, int):
            return httpx.Response(outcome)
        return httpx.Response(200, content=outcome, headers={"Content-Type": "image/jpeg"})


DEFAULT_PAYLOADS = {
    "dreepy.jpg": make_image_bytes(756, 1056, (40, 120, 200)),
    "lat_en.jpg": make_image_bytes(756, 1056, (200, 80, 40)),
    "lat_ja.jpg": make_image_bytes(756, 1056, (120, 40, 200)),
    "nameonly.jpg": make_image_bytes(756, 1056, (40, 160, 90)),
    "low.jpg": make_image_bytes(378, 528, (90, 90, 90)),
    "missing.jpg": 404,
    "buddy.jpg": make_image_bytes(756, 1056, (210, 170, 80)),
}


@contextmanager
def fake_client(settings, cards=None, payloads=None, extra_settings=None):
    settings.enable_online = True
    if extra_settings:
        for key, value in extra_settings.items():
            setattr(settings, key, value)
    db = Database(settings.db_url)
    server = ImageServer(payloads if payloads is not None else DEFAULT_PAYLOADS)
    download_client = httpx.Client(transport=httpx.MockTransport(server))
    provider = FakeProvider(cards if cards is not None else ALL_CARDS)
    service = CardService(
        settings, db, providers=[provider], download_client=download_client, sleep_fn=lambda s: None
    )
    app = create_app(settings, card_service=service)
    try:
        with TestClient(app) as client:
            yield client, server, provider
    finally:
        download_client.close()


@contextmanager
def offline_client(settings):
    settings.enable_online = False
    app = create_app(settings)
    with TestClient(app) as client:
        yield client


def create_flow_deck(client: TestClient) -> dict:
    response = client.post("/api/decks", json={"name": "Flow Deck", "text": FLOW_TEXT})
    assert response.status_code == 201, response.text
    return response.json()


def item_by_name(deck: dict, name: str) -> dict:
    return next(item for item in deck["items"] if item["name"] == name)


# --------------------------------------------------------------------- basics
def test_health_config_and_index(app_settings):
    app_settings.scrydex_api_key = "super-secret-key"
    app_settings.scrydex_team_id = "secret-team"
    with offline_client(app_settings) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        config_resp = client.get("/api/config")
        assert config_resp.status_code == 200
        text = config_resp.text
        assert "super-secret-key" not in text and "secret-team" not in text
        data = config_resp.json()
        assert data["providers"]["scrydex_configured"] is True
        assert data["providers"]["online_enabled"] is False
        assert data["limits"]["max_upload_mb"] == 15
        assert data["papers"]["A4"] == {"width_mm": 210.0, "height_mm": 297.0}
        assert data["default_settings"]["card_width_mm"] == 63.0
        assert data["status_labels"]["MATCHED"] == "已确认"

        home = client.get("/")
        assert home.status_code == 200
        assert "text/html" in home.headers["content-type"]
        assert client.get("/favicon.ico").status_code == 204


def test_untrusted_host_header_is_rejected(app_settings):
    with offline_client(app_settings) as client:
        response = client.get("/api/health", headers={"host": "evil.example"})
        assert response.status_code == 400


def test_example_deck_endpoint_is_a_valid_sixty_card_list(app_settings):
    with offline_client(app_settings) as client:
        text = client.get("/api/example-deck").json()["text"]
        parsed = client.post("/api/decks/parse", json={"text": text}).json()
        assert parsed["ok"] is True
        assert parsed["total_cards"] == 60
        assert parsed["counts"] == {"pokemon": 18, "trainer": 32, "energy": 10}
        assert not any("60" in w for w in parsed["warnings"])

        zh = client.get("/api/example-deck?lang=zh").json()
        assert zh["lang"] == "zh"
        parsed_zh = client.post("/api/decks/parse", json={"text": zh["text"]}).json()
        assert parsed_zh["ok"] is True
        assert parsed_zh["entry_count"] == 24
        assert parsed_zh["total_cards"] == 60
        assert parsed_zh["counts"] == {"pokemon": 18, "trainer": 32, "energy": 10}
        assert not any("60" in w for w in parsed_zh["warnings"])
        names = [c["name"] for c in parsed_zh["cards"]]
        assert "多龙梅西亚" in names and "多龙巴鲁托ex" in names
        assert "基本超能量" in names and "老大的指令" in names
        by_name = {c["name"]: c for c in parsed_zh["cards"]}
        assert by_name["多龙巴鲁托ex"]["set_code"] == "PRE" and by_name["多龙巴鲁托ex"]["number"] == "165"
        assert by_name["基本超能量"]["category"] == "energy"
        assert by_name["老大的指令"]["category"] == "trainer"
        assert by_name["多龙梅西亚"]["category"] == "pokemon"
        assert all(not c["needs_confirmation"] for c in parsed_zh["cards"])

        bad_lang = client.get("/api/example-deck?lang=fr")
        assert bad_lang.status_code == 422


def test_parse_preview_endpoint(app_settings):
    with offline_client(app_settings) as client:
        resp = client.post("/api/decks/parse", json={"text": FLOW_TEXT})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["total_cards"] == 9
        assert data["entry_count"] == 6
        assert data["counts"] == {"pokemon": 8, "trainer": 1, "energy": 0}
        assert any("60" in w for w in data["warnings"])
        name_only = next(c for c in data["cards"] if c["name"] == "Name Only")
        assert name_only["needs_confirmation"] is True and name_only["set_code"] == ""

        bad = client.post("/api/decks/parse", json={"text": "4 Dreepy PRE 71\nthis is invalid\n"}).json()
        assert bad["ok"] is False
        assert bad["errors"][0]["line_number"] == 2


def test_create_deck_rejects_unparseable_text_and_empty(app_settings):
    with offline_client(app_settings) as client:
        resp = client.post("/api/decks", json={"name": "Bad", "text": "no quantity here\n"})
        assert resp.status_code == 422
        detail = resp.json()["detail"]
        assert detail["errors"][0]["line_number"] == 1
        assert client.get("/api/decks").json()["decks"] == []


# --------------------------------------------------------------- matching flow
def test_full_matching_flow_and_deck_serialization(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        assert deck["name"] == "Flow Deck"
        assert deck["layout"]["cols"] == 3 and deck["layout"]["per_page"] == 9
        items = {item["name"]: item for item in deck["items"]}
        assert len(items) == 6

        dreepy = items["Dreepy"]
        assert dreepy["status"] == "MATCHED"
        assert dreepy["selected_card"]["name"] == "Dreepy"
        assert dreepy["image_url"].startswith("/media/cards/")
        assert (dreepy["image_width"], dreepy["image_height"]) == (756, 1056)
        assert dreepy["effective_dpi"] >= 300
        assert dreepy["warnings"] == []

        latias = items["Latias ex"]
        assert latias["status"] == "AMBIGUOUS"
        assert latias["selected_card"] is None
        assert latias["candidate_count"] == 2
        languages = {c["language"] for c in latias["candidates"]}
        assert languages == {"English", "Japanese"}
        assert all(c["image_url"] for c in latias["candidates"])
        assert all(c["image_url"].startswith("/media/cards/") for c in latias["candidates"])
        assert "人工确认" in latias["match_note"]
        assert "2 个候选" in latias["match_note"]

        budew = items["Budew"]
        assert budew["status"] == "MATCHED"
        assert budew["image_url"] is None
        assert budew["image_missing"] is True
        assert any("图片" in w for w in budew["warnings"])

        name_only = items["Name Only"]
        assert name_only["needs_confirmation"] is True
        assert name_only["status"] == "AMBIGUOUS"
        assert name_only["candidate_count"] == 1  # single candidate still needs confirmation

        mystery = items["Mystery Card"]
        assert mystery["status"] == "NOT_FOUND"
        assert mystery["candidates"] == []
        assert "未找到" in mystery["match_note"]

        assert items["Low Res"]["status"] == "MATCHED"
        assert items["Low Res"]["effective_dpi"] == pytest.approx(152.4, abs=0.5)
        assert any("分辨率偏低" in w for w in items["Low Res"]["warnings"])

        stats = deck["stats"]
        assert stats["total_cards"] == 9
        assert stats["print_total"] == 9
        assert stats["counts"]["pokemon"] == 8 and stats["counts"]["trainer"] == 1
        assert stats["unresolved_entries"] == 3  # Latias, Name Only, Mystery
        assert stats["missing_image_count"] == 1
        assert stats["low_res_count"] == 1
        assert any("60" in w for w in stats["warnings"])
        assert any("未完成匹配" in w for w in stats["warnings"])

        # Download URLs work and cached files exist.
        img = client.get(dreepy["image_url"])
        assert img.status_code == 200 and img.headers["content-type"].startswith("image/")
        files = list(app_settings.cards_dir.iterdir())
        assert len(files) >= 5

        # List + get endpoints.
        listed = client.get("/api/decks").json()["decks"]
        assert len(listed) == 1
        assert listed[0]["id"] == deck["id"] and listed[0]["total_cards"] == 9
        assert listed[0]["status_counts"]["AMBIGUOUS"] == 2
        assert listed[0]["needs_attention"] == 3
        fetched = client.get(f"/api/decks/{deck['id']}").json()
        assert fetched["id"] == deck["id"] and len(fetched["items"]) == 6


def test_confirm_candidate_manual_upload_skip_and_research(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]
        latias = item_by_name(deck, "Latias ex")
        ja = next(c for c in latias["candidates"] if c["language"] == "Japanese")

        # Confirm a specific candidate.
        resp = client.post(
            f"/api/decks/{deck_id}/items/{latias['id']}/confirm",
            json={"card_key": ja["key"]},
        )
        assert resp.status_code == 200, resp.text
        deck = resp.json()
        latias = item_by_name(deck, "Latias ex")
        assert latias["status"] == "MATCHED"
        assert latias["selected_card"]["key"] == ja["key"]
        assert latias["selected_card"]["language"] == "Japanese"
        assert latias["image_url"] and latias["image_missing"] is False
        assert "已人工确认" in latias["match_note"]

        # Confirm with unknown key → 404.
        bad = client.post(
            f"/api/decks/{deck_id}/items/{latias['id']}/confirm",
            json={"card_key": "nope:missing"},
        )
        assert bad.status_code == 404

        # Manual upload replaces the match (PNG upload, stored as sanitized JPEG).
        png = make_image_bytes(700, 980, (20, 180, 90), fmt="PNG")
        resp = client.post(
            f"/api/decks/{deck_id}/items/{latias['id']}/manual-image",
            files={"file": ("my-card.png", png, "image/png")},
        )
        assert resp.status_code == 200, resp.text
        deck = resp.json()
        latias = item_by_name(deck, "Latias ex")
        assert latias["status"] == "MANUAL"
        assert latias["selected_card"] is None
        assert latias["image_source"] == "manual"
        assert latias["image_url"].startswith("/media/uploads/manual_")
        assert (latias["image_width"], latias["image_height"]) == (700, 980)
        uploaded = client.get(latias["image_url"])
        assert uploaded.status_code == 200
        assert uploaded.content[:2] == b"\xff\xd8"  # re-encoded JPEG, original script bytes gone

        # Invalid uploads are rejected without changing the item.
        for filename, content, ctype in (
            ("evil.svg", b"<svg onload=alert(1)>", "image/svg+xml"),
            ("fake.jpg", b"<script>alert(1)</script>", "image/jpeg"),
            ("ok.exe", png, "application/octet-stream"),
        ):
            r = client.post(
                f"/api/decks/{deck_id}/items/{latias['id']}/manual-image",
                files={"file": (filename, content, ctype)},
            )
            assert r.status_code == 422, (filename, r.text)
        still = item_by_name(client.get(f"/api/decks/{deck_id}").json(), "Latias ex")
        assert still["status"] == "MANUAL"

        # Re-search clears the manual image and returns to AMBIGUOUS.
        resp = client.post(f"/api/decks/{deck_id}/items/{latias['id']}/search", json={})
        assert resp.status_code == 200
        latias = item_by_name(resp.json(), "Latias ex")
        assert latias["status"] == "AMBIGUOUS" and latias["image_source"] is None

        # Skip removes the item from the printed total but keeps print_quantity.
        budew = item_by_name(deck, "Budew")
        before_total = deck["stats"]["print_total"]
        resp = client.post(f"/api/decks/{deck_id}/items/{budew['id']}/skip")
        assert resp.status_code == 200
        deck = resp.json()
        budew = item_by_name(deck, "Budew")
        assert budew["status"] == "SKIPPED"
        assert budew["effective_print_quantity"] == 0
        assert budew["print_quantity"] == 1  # remembered for later
        assert deck["stats"]["print_total"] == before_total - 1
        assert deck["stats"]["skipped_entries"] == 1

        # Re-searching the skipped item restores its match.
        resp = client.post(f"/api/decks/{deck_id}/items/{budew['id']}/search", json={})
        deck = resp.json()
        budew = item_by_name(deck, "Budew")
        assert budew["status"] == "MATCHED"
        assert budew["effective_print_quantity"] == 1
        assert deck["stats"]["print_total"] == before_total

        # Name Only (no set/number) candidate remains ambiguous even with 1 candidate.
        name_only = item_by_name(deck, "Name Only")
        assert name_only["status"] == "AMBIGUOUS" and name_only["candidate_count"] == 1
        resp = client.post(
            f"/api/decks/{deck_id}/items/{name_only['id']}/confirm",
            json={"card_key": name_only["candidates"][0]["key"]},
        )
        assert item_by_name(resp.json(), "Name Only")["status"] == "MATCHED"


def test_quantity_print_quantity_and_bulk_selection(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]
        dreepy = item_by_name(deck, "Dreepy")

        # Changing deck quantity keeps "print all" in sync.
        resp = client.patch(f"/api/decks/{deck_id}/items/{dreepy['id']}", json={"quantity": 6})
        assert resp.status_code == 200
        deck = resp.json()
        dreepy = item_by_name(deck, "Dreepy")
        assert (dreepy["quantity"], dreepy["print_quantity"]) == (6, 6)
        assert deck["stats"]["total_cards"] == 11
        assert deck["stats"]["print_total"] == 11

        # Custom print quantity selects only some copies.
        resp = client.patch(f"/api/decks/{deck_id}/items/{dreepy['id']}", json={"print_quantity": 2})
        deck = resp.json()
        dreepy = item_by_name(deck, "Dreepy")
        assert (dreepy["quantity"], dreepy["print_quantity"], dreepy["effective_print_quantity"]) == (6, 2, 2)
        assert deck["stats"]["print_total"] == 7
        assert deck["stats"]["print_entries"] == 6

        # Reducing quantity clamps a custom print quantity.
        resp = client.patch(f"/api/decks/{deck_id}/items/{dreepy['id']}", json={"quantity": 1})
        deck = resp.json()
        dreepy = item_by_name(deck, "Dreepy")
        assert (dreepy["quantity"], dreepy["print_quantity"]) == (1, 1)

        # print_quantity > quantity is clamped, not accepted.
        resp = client.patch(f"/api/decks/{deck_id}/items/{dreepy['id']}", json={"print_quantity": 50})
        assert item_by_name(resp.json(), "Dreepy")["print_quantity"] == 1

        # Validation errors.
        assert client.patch(f"/api/decks/{deck_id}/items/{dreepy['id']}", json={"quantity": 0}).status_code == 422
        assert client.patch(f"/api/decks/{deck_id}/items/{dreepy['id']}", json={"print_quantity": -1}).status_code == 422
        assert client.patch(f"/api/decks/{deck_id}/items/999999", json={"quantity": 2}).status_code == 404

        # Bulk: none → every item excluded; all → back to full quantities.
        resp = client.post(f"/api/decks/{deck_id}/items/bulk", json={"action": "none"})
        deck = resp.json()
        assert deck["stats"]["print_total"] == 0
        assert all(item["print_quantity"] == 0 for item in deck["items"])

        resp = client.post(f"/api/decks/{deck_id}/items/bulk", json={"action": "all"})
        deck = resp.json()
        assert deck["stats"]["print_total"] == deck["stats"]["total_cards"]
        assert all(i["print_quantity"] == i["quantity"] for i in deck["items"])

        # Bulk update specific items: choose only two single cards to compose a sheet.
        latias = item_by_name(deck, "Latias ex")
        name_only = item_by_name(deck, "Name Only")
        resp = client.post(
            f"/api/decks/{deck_id}/items/bulk",
            json={
                "action": "update",
                "items": [
                    {"item_id": latias["id"], "print_quantity": 0},
                    {"item_id": name_only["id"], "print_quantity": 1, "quantity": 1},
                    {"item_id": dreepy["id"], "print_quantity": 0},
                ],
            },
        )
        deck = resp.json()
        assert item_by_name(deck, "Latias ex")["print_quantity"] == 0
        assert item_by_name(deck, "Name Only")["print_quantity"] == 1
        assert item_by_name(deck, "Dreepy")["print_quantity"] == 0
        assert deck["stats"]["total_cards"] == 6
        assert deck["stats"]["print_total"] == 4
        assert deck["stats"]["print_entries"] == 4


def test_batch_match_only_unresolved_and_re_search_all(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]
        calls_before = len(provider.calls)
        resp = client.post(
            f"/api/decks/{deck_id}/match",
            json={"force_refresh": False, "only_unresolved": True},
        )
        assert resp.status_code == 200
        # Unresolved entries are re-searched; they stay the same because the
        # provider data is unchanged (Mystery still missing, Latias still 2 candidates).
        deck = resp.json()
        assert item_by_name(deck, "Latias ex")["status"] == "AMBIGUOUS"
        assert item_by_name(deck, "Mystery Card")["status"] == "NOT_FOUND"
        assert len(provider.calls) > calls_before

        # A new card appears at the provider: re-search makes Mystery match.
        provider.cards.append(card("mys-1", "Mystery Card", "XYZ", "999", f"{IMG}/dreepy.jpg"))
        resp = client.post(
            f"/api/decks/{deck_id}/match",
            json={"force_refresh": True, "only_unresolved": True},
        )
        deck = resp.json()
        assert item_by_name(deck, "Mystery Card")["status"] == "MATCHED"
        assert item_by_name(deck, "Mystery Card")["image_url"] is not None

        # Explicit item_ids works too.
        latias = item_by_name(deck, "Latias ex")
        resp = client.post(
            f"/api/decks/{deck_id}/match",
            json={"force_refresh": True, "item_ids": [latias["id"]]},
        )
        assert item_by_name(resp.json(), "Latias ex")["status"] == "AMBIGUOUS"


def test_online_failure_is_surfaced_and_local_cache_keeps_working(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]
        dreepy = item_by_name(deck, "Dreepy")

        # Provider now fails: forced refresh falls back to the cached card.
        from app.providers.base import ProviderUnavailableError

        def boom(query):
            provider.calls.append(query)
            raise ProviderUnavailableError("连接失败：测试离线")

        provider.search = boom  # type: ignore[method-assign]
        resp = client.post(f"/api/decks/{deck_id}/items/{dreepy['id']}/search", json={})
        assert resp.status_code == 200
        deck = resp.json()
        dreepy = item_by_name(deck, "Dreepy")
        assert dreepy["status"] == "MATCHED"
        assert dreepy["image_url"] is not None and dreepy["image_missing"] is False

        # Even if the failure prevents online lookup, matching a new unknown card
        # returns NOT_FOUND with the provider error in the note.
        resp = client.post(
            "/api/decks",
            json={"name": "Offline", "text": "1 Totally New Card ZZZ 123\n"},
        )
        assert resp.status_code == 201
        new_item = resp.json()["items"][0]
        assert new_item["status"] == "NOT_FOUND"
        assert "Fake Provider" in new_item["match_note"]


# ---------------------------------------------------------------- deck editing
def test_settings_update_layout_and_validation(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]

        resp = client.patch(f"/api/decks/{deck_id}", json={"name": "  Renamed   Deck  "})
        assert resp.json()["name"] == "Renamed Deck"

        resp = client.patch(f"/api/decks/{deck_id}", json={"settings": {"paper": "A5"}})
        assert resp.status_code == 200
        data = resp.json()
        assert data["settings"]["paper"] == "A5"
        assert data["settings"]["card_width_mm"] == 63.0  # untouched defaults preserved
        assert data["layout"]["cols"] == 2 and data["layout"]["rows"] == 2
        assert data["layout"]["per_page"] == 4
        assert any("自动调整" in w for w in data["layout"]["warnings"])

        # Custom card size, gaps, toggles, offsets.
        resp = client.patch(
            f"/api/decks/{deck_id}",
            json={
                "settings": {
                    "paper": "A4", "columns": 2, "card_width_mm": 70, "card_height_mm": 95,
                    "gap_x_mm": 0, "gap_y_mm": 4, "margin_mm": 10,
                    "cut_marks": False, "card_border": True, "flip": "short",
                    "offset_x_mm": 1.2, "offset_y_mm": -0.8,
                }
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["settings"]["cut_marks"] is False
        assert data["settings"]["card_border"] is True
        assert data["layout"]["cols"] == 2 and data["layout"]["card_w_mm"] == 70.0
        assert data["layout"]["rows"] == 2  # floor((277 + 4) / (95 + 4)) = 2

        # Invalid values are rejected and leave stored settings untouched.
        for bad in (
            {"paper": "B5"},
            {"columns": 0},
            {"columns": 13},
            {"gap_x_mm": -1},
            {"flip": "diagonal"},
            {"card_width_mm": 5},
            {"back_image": "cards/../pokeprint.db"},
            {"back_image": "uploads/whatever.jpg"},
        ):
            r = client.patch(f"/api/decks/{deck_id}", json={"settings": bad})
            assert r.status_code == 422, (bad, r.text)
        unchanged = client.get(f"/api/decks/{deck_id}").json()
        assert unchanged["settings"]["paper"] == "A4"
        assert unchanged["settings"]["columns"] == 2

        assert client.get("/api/decks/99999").status_code == 404
        assert client.patch("/api/decks/99999", json={"name": "x"}).status_code == 404


def test_back_image_upload_and_settings_binding(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]
        back_bytes = make_image_bytes(1260, 1760, (30, 30, 30), fmt="PNG")
        resp = client.post(
            "/api/back-image", files={"file": ("back.png", back_bytes, "image/png")}
        )
        assert resp.status_code == 200, resp.text
        info = resp.json()
        assert info["path"].startswith("back/back_") and info["path"].endswith(".jpg")
        assert info["url"] == "/media/" + info["path"]
        assert (info["width"], info["height"]) == (1260, 1760)
        assert client.get(info["url"]).status_code == 200
        assert (app_settings.data_dir / info["path"]).is_file()

        resp = client.patch(
            f"/api/decks/{deck_id}",
            json={"settings": {"back_image": info["path"], "back_enabled": True, "duplex": True}},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["settings"]["back_image"] == info["path"]
        assert data["settings"]["back_enabled"] is True and data["settings"]["duplex"] is True

        # Bad back uploads.
        for filename, content, ctype in (
            ("back.svg", b"<svg/>", "image/svg+xml"),
            ("back.png", b"not an image", "image/png"),
        ):
            r = client.post("/api/back-image", files={"file": (filename, content, ctype)})
            assert r.status_code == 422


def test_upload_size_limit_is_enforced(app_settings):
    with fake_client(app_settings, extra_settings={"max_upload_bytes": 2048}) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]
        item = deck["items"][0]
        import os
        from PIL import Image

        buf = io.BytesIO()
        Image.frombytes("RGB", (120, 160), os.urandom(120 * 160 * 3)).save(buf, "PNG")
        big = buf.getvalue()  # random noise → far above 2048 bytes
        assert len(big) > 2048
        resp = client.post(
            f"/api/decks/{deck_id}/items/{item['id']}/manual-image",
            files={"file": ("big.png", big, "image/png")},
        )
        assert resp.status_code == 422
        assert "过大" in resp.json()["detail"]["message"]
        resp2 = client.post("/api/back-image", files={"file": ("big.png", big, "image/png")})
        assert resp2.status_code == 422


# -------------------------------------------------------------------- PDF / API
def test_preflight_export_and_outputs_end_to_end(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = client.post("/api/decks", json={"name": "Ten Dreepy", "text": TEN_DREEPY_TEXT}).json()
        deck_id = deck["id"]
        assert deck["items"][0]["status"] == "MATCHED" and len(deck["items"]) == 1

        back_info = client.post(
            "/api/back-image",
            files={"file": ("back.png", make_image_bytes(1260, 1760, (60, 60, 60), fmt="PNG"), "image/png")},
        ).json()
        resp = client.patch(
            f"/api/decks/{deck_id}",
            json={
                "settings": {
                    "paper": "A4", "card_width_mm": 63, "card_height_mm": 88, "columns": 3,
                    "gap_x_mm": 3, "gap_y_mm": 3, "cut_marks": True, "card_border": False,
                    "back_image": back_info["path"], "back_enabled": True, "duplex": True,
                    "flip": "long", "offset_x_mm": 0, "offset_y_mm": 0,
                }
            },
        )
        assert resp.status_code == 200, resp.text

        pre = client.post(f"/api/decks/{deck_id}/preflight?mode=both").json()
        assert pre["ok"] is True and pre["errors"] == []
        assert pre["total_cards"] == 10
        assert pre["layout"]["per_page"] == 9
        assert (pre["front_pages"], pre["back_pages"], pre["pages"]) == (2, 2, 4)
        assert pre["needs_low_res_ack"] is False
        assert pre["duplex_active"] is True

        resp = client.post(f"/api/decks/{deck_id}/export", json={"mode": "both"})
        assert resp.status_code == 200, resp.text
        result = resp.json()
        assert result["pages"] == 4
        assert (result["front_pages"], result["back_pages"]) == (2, 2)
        assert result["size_bytes"] > 1000 and result["size_bytes"] == result["output"]["size_bytes"]
        output = result["output"]
        assert output["mode"] == "both" and output["pages"] == 4
        pdf_path = app_settings.pdf_dir / output["filename"]
        assert pdf_path.is_file() and pdf_path.stat().st_size == result["size_bytes"]
        assert len(PdfReader(str(pdf_path)).pages) == 4

        inline = client.get(f"/api/outputs/{output['id']}/file?inline=1")
        assert inline.status_code == 200
        assert inline.headers["content-type"] == "application/pdf"
        assert inline.content[:5] == b"%PDF-"
        assert "inline" in inline.headers.get("content-disposition", "")

        download = client.get(f"/api/outputs/{output['id']}/file")
        assert download.status_code == 200
        assert "attachment" in download.headers.get("content-disposition", "")
        from urllib.parse import quote

        assert quote(output["filename"]) in download.headers.get("content-disposition", "")

        # Front-only and back-only exports.
        front = client.post(f"/api/decks/{deck_id}/export", json={"mode": "front"}).json()
        assert (front["pages"], front["front_pages"], front["back_pages"]) == (2, 2, 0)
        back = client.post(f"/api/decks/{deck_id}/export", json={"mode": "back"}).json()
        assert (back["pages"], back["front_pages"], back["back_pages"]) == (2, 0, 2)

        # Outputs listing.
        outputs = client.get(f"/api/decks/{deck_id}/outputs").json()["outputs"]
        assert len(outputs) == 3
        assert {o["mode"] for o in outputs} == {"both", "front", "back"}
        deck_again = client.get(f"/api/decks/{deck_id}").json()
        assert len(deck_again["outputs"]) == 3

        # Calibration test PDF.
        cal = client.get(f"/api/decks/{deck_id}/calibration.pdf")
        assert cal.status_code == 200
        assert cal.headers["content-type"] == "application/pdf"
        assert cal.content[:5] == b"%PDF-"
        assert len(PdfReader(io.BytesIO(cal.content)).pages) == 4

        # Unknown output → 404.
        assert client.get("/api/outputs/99999/file").status_code == 404


def test_export_blocked_for_unresolved_cards_and_missing_back(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = create_flow_deck(client)
        deck_id = deck["id"]
        # Items still unresolved → blocked, with details and no output record.
        resp = client.post(f"/api/decks/{deck_id}/export", json={"mode": "both"})
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert detail["code"] == "pdf_blocked"
        joined = " ".join(detail["errors"])
        assert "Latias ex" in joined and "Mystery Card" in joined
        assert client.get(f"/api/decks/{deck_id}/outputs").json()["outputs"] == []
        assert list(app_settings.pdf_dir.iterdir()) == []

        # Resolve by skipping the three unresolved entries → Budew has no image,
        # so it still blocks.
        for name in ("Latias ex", "Name Only", "Mystery Card"):
            item = item_by_name(deck, name)
            client.post(f"/api/decks/{deck_id}/items/{item['id']}/skip")
        pre = client.post(f"/api/decks/{deck_id}/preflight?mode=both").json()
        assert pre["ok"] is False
        assert any("Budew" in e for e in pre["errors"])

        # Manually upload an image for Budew → now printable, but no back image.
        budew = item_by_name(deck, "Budew")
        upload = client.post(
            f"/api/decks/{deck_id}/items/{budew['id']}/manual-image",
            files={"file": ("budew.png", make_image_bytes(756, 1056, (20, 200, 120), fmt="PNG"), "image/png")},
        )
        assert upload.status_code == 200
        client.patch(
            f"/api/decks/{deck_id}",
            json={"settings": {"duplex": True, "back_enabled": True}},
        )
        pre = client.post(f"/api/decks/{deck_id}/preflight?mode=both").json()
        assert pre["ok"] is False
        assert any("卡背" in e for e in pre["errors"])
        resp = client.post(f"/api/decks/{deck_id}/export", json={"mode": "both"})
        assert resp.status_code == 409
        # Single-sided export is allowed without a back image (Low Res is still
        # printed, so its low-resolution acknowledgement is required).
        single = client.post(
            f"/api/decks/{deck_id}/export", json={"mode": "front", "allow_low_res": True}
        )
        assert single.status_code == 200, single.text
        assert single.json()["pages"] == 1


def test_low_resolution_acknowledgement_flow_over_api(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = client.post("/api/decks", json={"name": "Low Res", "text": "1 Low Res LOW 1\n"}).json()
        deck_id = deck["id"]
        pre = client.post(f"/api/decks/{deck_id}/preflight?mode=front").json()
        assert pre["ok"] is True
        assert pre["needs_low_res_ack"] is True and len(pre["low_res"]) == 1

        blocked = client.post(f"/api/decks/{deck_id}/export", json={"mode": "front"})
        assert blocked.status_code == 409
        detail = blocked.json()["detail"]
        assert detail["code"] == "low_res_ack_required"
        assert detail["low_res"][0]["name"] == "Low Res"
        assert client.get(f"/api/decks/{deck_id}/outputs").json()["outputs"] == []

        ok = client.post(
            f"/api/decks/{deck_id}/export", json={"mode": "front", "allow_low_res": True}
        )
        assert ok.status_code == 200, ok.text
        data = ok.json()
        assert data["low_res_acknowledged"] is True
        assert data["pages"] == 1
        assert len(client.get(f"/api/decks/{deck_id}/outputs").json()["outputs"]) == 1


def test_save_project_writes_json_snapshot(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = client.post("/api/decks", json={"name": "快照项目", "text": TEN_DREEPY_TEXT}).json()
        deck_id = deck["id"]
        client.patch(f"/api/decks/{deck_id}", json={"settings": {"columns": 2}})
        resp = client.post(f"/api/decks/{deck_id}/save")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["ok"] is True and data["saved_at"]
        assert data["snapshot"] == f"data/decks/deck_{deck_id}.json"
        assert data["deck"]["name"] == "快照项目"
        snapshot_path = app_settings.decks_dir / f"deck_{deck_id}.json"
        assert snapshot_path.is_file()
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        assert snapshot["deck"]["id"] == deck_id
        assert snapshot["deck"]["settings"]["columns"] == 2
        assert snapshot["deck"]["items"][0]["name"] == "Dreepy"
        assert client.post("/api/decks/99999/save").status_code == 404


def test_delete_deck_keeps_cached_card_images_and_removes_outputs(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = client.post("/api/decks", json={"name": "To Delete", "text": TEN_DREEPY_TEXT}).json()
        deck_id = deck["id"]
        cached_image = app_settings.data_dir / item_by_name(deck, "Dreepy")["image_url"].replace("/media/", "")
        assert cached_image.is_file()
        export = client.post(f"/api/decks/{deck_id}/export", json={"mode": "front"}).json()
        pdf_path = app_settings.pdf_dir / export["output"]["filename"]
        assert pdf_path.is_file()
        upload = client.post(
            f"/api/decks/{deck_id}/items/{deck['items'][0]['id']}/manual-image",
            files={"file": ("x.png", make_image_bytes(756, 1056, (1, 2, 3), fmt="PNG"), "image/png")},
        )
        assert upload.status_code == 200
        manual_path = app_settings.data_dir / item_by_name(upload.json(), "Dreepy")["image_url"].replace("/media/", "")

        resp = client.delete(f"/api/decks/{deck_id}")
        assert resp.status_code == 200 and resp.json() == {"ok": True}
        assert client.get(f"/api/decks/{deck_id}").status_code == 404
        assert cached_image.is_file(), "public cached card images must never be deleted with a deck"
        assert manual_path.is_file()
        assert not pdf_path.exists()
        assert client.get(f"/api/decks").json()["decks"] == []


def test_deck_data_persists_across_app_restarts(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = client.post("/api/decks", json={"name": "Persisted", "text": TEN_DREEPY_TEXT}).json()
        deck_id = deck["id"]
        client.patch(f"/api/decks/{deck_id}", json={"settings": {"columns": 2}})

    # A brand-new app instance pointing at the same SQLite DB reopens the project.
    with offline_client(app_settings) as client:
        reopened = client.get(f"/api/decks/{deck_id}").json()
        assert reopened["name"] == "Persisted"
        assert reopened["settings"]["columns"] == 2
        assert reopened["items"][0]["name"] == "Dreepy"
        # Cached image is still usable offline.
        assert reopened["items"][0]["image_url"] is not None
        assert client.get(reopened["items"][0]["image_url"]).status_code == 200


# ------------------------------------------------------- manual search & add
def test_card_search_endpoint_single_card_lookup(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        # Validation: need a name OR both set code and number.
        assert client.get("/api/cards/search").status_code == 422
        assert client.get("/api/cards/search?set_code=PRE").status_code == 422
        assert client.get("/api/cards/search?name=%20%20").status_code == 422

        # Search by set code + number only (no name).
        res = client.get("/api/cards/search?set_code=pre&number=71")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["count"] == 1 and data["source"] == "fake" and data["cached"] is False
        card = data["results"][0]
        assert card["name"] == "Dreepy" and card["set_code"] == "PRE" and card["card_number"] == "71"
        assert card["key"] == "fake:sv8pt5-71"
        assert card["image_url"].startswith("/media/cards/")
        assert card["local_image"] is True
        assert card["dpi"] == pytest.approx(304.8, abs=0.5)
        assert card["aspect_deviation"] == pytest.approx(0.0, abs=0.001)
        assert card["set_name"] == "Prismatic Evolutions" and card["language"] == "English"

        # Explicit searches are online-first by default (so name search returns
        # every candidate the provider knows); the image is reused, not re-downloaded.
        calls_after_first = len(provider.calls)
        again = client.get("/api/cards/search?set_code=PRE&number=71").json()
        assert again["source"] == "fake" and again["cached"] is False
        assert again["results"][0]["key"] == card["key"]
        assert len(provider.calls) > calls_after_first

        # refresh=0 opts into the fast cache-first path (served without network).
        calls_before_cached = len(provider.calls)
        cached = client.get("/api/cards/search?set_code=PRE&number=71&refresh=0").json()
        assert cached["source"] == "cache" and cached["cached"] is True
        assert cached["results"][0]["key"] == card["key"]
        assert len(provider.calls) == calls_before_cached

        # Name-only search can return several candidates; the user picks one.
        multi = client.get("/api/cards/search?name=Latias").json()
        assert multi["count"] == 2
        assert {r["language"] for r in multi["results"]} == {"English", "Japanese"}
        assert all(r["image_url"] for r in multi["results"])

        # Name + set code + number narrows to the matching card(s).
        exact = client.get("/api/cards/search?name=Latias%20ex&set_code=SSP&number=76").json()
        assert exact["count"] == 1 and exact["results"][0]["language"] == "English"

        # No results → empty list, no error.
        none = client.get("/api/cards/search?name=Completely%20Unknown%20Card").json()
        assert none["count"] == 0 and none["results"] == []


def test_manual_print_list_add_from_search_and_custom_cards(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        # Blank print list.
        created = client.post("/api/print-lists", json={"name": "我的单卡清单"})
        assert created.status_code == 201, created.text
        deck = created.json()
        deck_id = deck["id"]
        assert deck["name"] == "我的单卡清单"
        assert deck["items"] == []
        assert deck["stats"]["manual_list"] is True
        assert deck["layout"]["cols"] == 3 and deck["layout"]["per_page"] == 9
        default_named = client.post("/api/print-lists").json()
        assert default_named["name"].startswith("打印清单 ")

        # ---- add a card from search (quantity 2), then add it again (merges).
        found = client.get("/api/cards/search?name=Dreepy&set_code=PRE&number=71").json()["results"][0]
        resp = client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": found["key"], "quantity": 2},
        )
        assert resp.status_code == 200, resp.text
        deck = resp.json()
        assert len(deck["items"]) == 1
        item = deck["items"][0]
        assert item["name"] == "Dreepy" and item["quantity"] == 2 and item["print_quantity"] == 2
        assert item["status"] == "MATCHED" and item["line_number"] == 0
        assert item["category"] == "pokemon" and item["needs_confirmation"] is False
        assert item["match_strategy"] == "manual_search"
        assert "通过手动搜索添加" in item["match_note"]
        assert item["selected_card"]["key"] == found["key"]
        assert item["image_url"].startswith("/media/cards/")
        assert item["image_missing"] is False
        assert deck["stats"]["total_cards"] == 2 and deck["stats"]["print_total"] == 2
        assert deck["stats"]["manual_list"] is True
        assert deck["stats"]["warnings"] == []  # print list, no 60-card deck warning

        resp = client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": found["key"], "quantity": 1},
        )
        deck = resp.json()
        assert len(deck["items"]) == 1
        assert (deck["items"][0]["quantity"], deck["items"][0]["print_quantity"]) == (3, 3)

        # Adding another card from multi-candidate search results adds a separate row.
        multi = client.get("/api/cards/search?name=Latias").json()["results"]
        ja = next(r for r in multi if r["language"] == "Japanese")
        deck = client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": ja["key"], "quantity": 1},
        ).json()
        assert len(deck["items"]) == 2
        assert deck["items"][1]["name"] == "ラティアスex"
        assert [i["position"] for i in deck["items"]] == [0, 1]
        assert deck["stats"]["total_cards"] == 4

        # Validation errors.
        assert client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": "nope:missing", "quantity": 1},
        ).status_code == 404
        assert client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": found["key"], "quantity": 0},
        ).status_code == 422
        assert client.post(
            "/api/print-lists/99999/items/from-card",
            json={"card_key": found["key"], "quantity": 1},
        ).status_code == 404

        # ---- custom card (not found in any database) with uploaded image.
        hi = make_image_bytes(756, 1056, (12, 120, 200), fmt="PNG")
        resp = client.post(
            f"/api/print-lists/{deck_id}/items/custom",
            data={"name": "自印测试卡", "set_code": "cus", "number": "001", "quantity": "2"},
            files={"file": ("custom.png", hi, "image/png")},
        )
        assert resp.status_code == 200, resp.text
        deck = resp.json()
        assert len(deck["items"]) == 3
        custom = deck["items"][2]
        assert custom["name"] == "自印测试卡" and custom["set_code"] == "CUS" and custom["number"] == "001"
        assert custom["quantity"] == 2 and custom["print_quantity"] == 2
        assert custom["status"] == "MANUAL" and custom["match_strategy"] == "custom_manual"
        assert custom["selected_card"] is None
        assert custom["image_source"] == "manual" and custom["image_url"].startswith("/media/uploads/")
        assert "手动添加的自定义卡牌" in custom["match_note"]
        assert deck["stats"]["total_cards"] == 6

        # Same custom card again merges into the existing row.
        deck = client.post(
            f"/api/print-lists/{deck_id}/items/custom",
            data={"name": "自印测试卡", "set_code": "CUS", "number": "001", "quantity": "1"},
            files={"file": ("custom.png", hi, "image/png")},
        ).json()
        assert len(deck["items"]) == 3
        assert deck["items"][2]["quantity"] == 3 and deck["items"][2]["print_quantity"] == 3
        assert deck["stats"]["total_cards"] == 7

        # Invalid custom additions.
        assert client.post(
            f"/api/print-lists/{deck_id}/items/custom",
            data={"name": "No File", "quantity": "1"},
        ).status_code == 422
        assert client.post(
            f"/api/print-lists/{deck_id}/items/custom",
            data={"name": "   ", "quantity": "1"},
            files={"file": ("x.png", hi, "image/png")},
        ).status_code == 422
        assert client.post(
            f"/api/print-lists/{deck_id}/items/custom",
            data={"name": "Bad Image", "quantity": "1"},
            files={"file": ("x.png", b"not an image", "image/png")},
        ).status_code == 422

        # ---- selection & print quantity editing works on the manual list.
        dreepy = deck["items"][0]
        deck = client.patch(
            f"/api/decks/{deck_id}/items/{dreepy['id']}", json={"print_quantity": 1}
        ).json()
        assert deck["stats"]["print_total"] == 5  # 1 + 1 + 3
        deck = client.post(f"/api/decks/{deck_id}/items/bulk", json={"action": "none"}).json()
        assert deck["stats"]["print_total"] == 0
        deck = client.post(f"/api/decks/{deck_id}/items/bulk", json={"action": "all"}).json()
        assert deck["stats"]["print_total"] == 7

        # ---- preflight + export directly from the manual list (no 60-card warning).
        pre = client.post(f"/api/decks/{deck_id}/preflight?mode=front").json()
        assert pre["ok"] is True and pre["errors"] == []
        assert pre["total_cards"] == 7 and pre["front_pages"] == 1 and pre["pages"] == 1
        assert not any("60" in w for w in pre["warnings"])
        export = client.post(f"/api/decks/{deck_id}/export", json={"mode": "front"})
        assert export.status_code == 200, export.text
        assert export.json()["pages"] == 1 and export.json()["size_bytes"] > 1000

        # ---- remove one row (print list management); cached images are kept.
        victim = deck["items"][1]
        cached_path = app_settings.data_dir / victim["image_url"].replace("/media/", "")
        assert cached_path.is_file()
        resp = client.delete(f"/api/print-lists/{deck_id}/items/{victim['id']}")
        assert resp.status_code == 200
        deck = resp.json()
        assert len(deck["items"]) == 2
        assert all(i["name"] != "ラティアスex" for i in deck["items"])
        assert deck["stats"]["total_cards"] == 6
        assert cached_path.is_file()
        assert client.delete(f"/api/print-lists/{deck_id}/items/{victim['id']}").status_code == 404
        assert client.delete(f"/api/print-lists/99999/items/{victim['id']}").status_code == 404

        # History lists the manual project like any other project.
        listed = client.get("/api/decks").json()["decks"]
        assert any(d["id"] == deck_id and d["name"] == "我的单卡清单" for d in listed)


def test_manual_hd_upload_for_low_resolution_search_results(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        # Search finds the card, but its online image is only ~152 DPI.
        found = client.get("/api/cards/search?name=Low%20Res&set_code=LOW&number=1")
        assert found.status_code == 200, found.text
        data = found.json()
        assert data["count"] == 1
        card = data["results"][0]
        assert card["name"] == "Low Res" and card["key"] == "fake:low-1"
        assert 150 <= card["dpi"] <= 155
        low_key = card["key"]

        deck = client.post("/api/print-lists", json={"name": "高清上传测试"}).json()
        deck_id = deck["id"]

        # 1) Upload own HD image for a card not yet in the list → MANUAL row.
        hd = make_image_bytes(1512, 2112, (18, 90, 160), fmt="PNG")  # exact 63:88, ~609.6 DPI
        resp = client.post(
            f"/api/print-lists/{deck_id}/items/from-card-manual",
            data={"card_key": low_key, "quantity": "2"},
            files={"file": ("hd_scan.png", hd, "image/png")},
        )
        assert resp.status_code == 200, resp.text
        deck = resp.json()
        assert len(deck["items"]) == 1
        item = deck["items"][0]
        assert item["status"] == "MANUAL"
        assert item["name"] == "Low Res" and item["set_code"] == "LOW" and item["number"] == "1"
        assert item["quantity"] == 2 and item["print_quantity"] == 2
        assert item["match_strategy"] == "manual_upload"
        assert item["selected_card"] is None
        assert item["linked_card_key"] == low_key
        assert item["image_source"] == "manual" and item["image_url"].startswith("/media/uploads/")
        assert (item["image_width"], item["image_height"]) == (1512, 2112)
        assert item["effective_dpi"] == pytest.approx(609.6, abs=0.5)
        assert item["image_missing"] is False
        assert item["warnings"] == []
        assert "手动上传的高清图片" in item["match_note"]
        assert deck["stats"]["manual_list"] is True and deck["stats"]["warnings"] == []
        manual_image_url = item["image_url"]

        # The uploaded image now passes preflight without any low-res acknowledgement.
        pre = client.post(f"/api/decks/{deck_id}/preflight?mode=front").json()
        assert pre["ok"] is True and pre["needs_low_res_ack"] is False and pre["low_res"] == []
        assert pre["total_cards"] == 2

        # 2) Uploading again for the same card replaces the image and keeps quantities.
        std = make_image_bytes(756, 1056, (18, 120, 90), fmt="PNG")
        resp = client.post(
            f"/api/print-lists/{deck_id}/items/from-card-manual",
            data={"card_key": low_key, "quantity": "5"},
            files={"file": ("another.png", std, "image/png")},
        )
        assert resp.status_code == 200, resp.text
        deck = resp.json()
        assert len(deck["items"]) == 1
        item = deck["items"][0]
        assert item["status"] == "MANUAL"
        assert (item["quantity"], item["print_quantity"]) == (2, 2)  # replace-only
        assert (item["image_width"], item["image_height"]) == (756, 1056)
        assert item["effective_dpi"] == pytest.approx(304.8, abs=0.5)
        replaced_url = item["image_url"]
        assert replaced_url != manual_image_url
        assert item["linked_card_key"] == low_key

        # 3) Adding the same card from search again merges into the MANUAL row and
        #    keeps the user's uploaded image.
        resp = client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": low_key, "quantity": 1},
        )
        deck = resp.json()
        assert len(deck["items"]) == 1
        item = deck["items"][0]
        assert (item["quantity"], item["print_quantity"]) == (3, 3)
        assert item["status"] == "MANUAL" and item["image_url"] == replaced_url
        assert item["image_source"] == "manual"

        # 4) Regular step-2 image replacement keeps the card link as well.
        resp = client.post(
            f"/api/decks/{deck_id}/items/{item['id']}/manual-image",
            files={"file": ("step2.png", make_image_bytes(1260, 1760, (80, 40, 120), fmt="PNG"), "image/png")},
        )
        assert resp.status_code == 200
        item = resp.json()["items"][0]
        assert item["status"] == "MANUAL" and item["linked_card_key"] == low_key
        assert (item["image_width"], item["image_height"]) == (1260, 1760)

        # 5) A normal matched card converted to MANUAL by upload stays merged too.
        dreepy = client.get("/api/cards/search?name=Dreepy&set_code=PRE&number=71").json()["results"][0]
        deck2 = client.post("/api/print-lists", json={"name": "替换已匹配卡"}).json()
        deck2_id = deck2["id"]
        deck2 = client.post(
            f"/api/print-lists/{deck2_id}/items/from-card",
            json={"card_key": dreepy["key"], "quantity": 2},
        ).json()
        assert deck2["items"][0]["status"] == "MATCHED"
        resp = client.post(
            f"/api/print-lists/{deck2_id}/items/from-card-manual",
            data={"card_key": dreepy["key"], "quantity": "9"},
            files={"file": ("dreepy_hd.png", make_image_bytes(1512, 2112, (40, 90, 200), fmt="PNG"), "image/png")},
        )
        assert resp.status_code == 200, resp.text
        deck2 = resp.json()
        assert len(deck2["items"]) == 1
        d_item = deck2["items"][0]
        assert d_item["status"] == "MANUAL" and d_item["linked_card_key"] == dreepy["key"]
        assert d_item["selected_card"] is None
        assert (d_item["quantity"], d_item["print_quantity"]) == (2, 2)
        assert d_item["image_source"] == "manual" and d_item["effective_dpi"] > 600
        assert d_item["warnings"] == []
        # Adding from search again merges and keeps MANUAL + uploaded image.
        deck2 = client.post(
            f"/api/print-lists/{deck2_id}/items/from-card",
            json={"card_key": dreepy["key"], "quantity": 1},
        ).json()
        assert len(deck2["items"]) == 1
        assert deck2["items"][0]["quantity"] == 3 and deck2["items"][0]["status"] == "MANUAL"
        assert deck2["items"][0]["image_source"] == "manual"

        # 6) Validation errors for the upload endpoint.
        assert client.post(
            f"/api/print-lists/{deck2_id}/items/from-card-manual",
            data={"card_key": dreepy["key"], "quantity": "1"},
        ).status_code == 422
        assert client.post(
            f"/api/print-lists/{deck2_id}/items/from-card-manual",
            data={"card_key": dreepy["key"], "quantity": "1"},
            files={"file": ("bad.png", b"not an image", "image/png")},
        ).status_code == 422
        assert client.post(
            f"/api/print-lists/{deck2_id}/items/from-card-manual",
            data={"card_key": "nope:missing", "quantity": "1"},
            files={"file": ("hd.png", std, "image/png")},
        ).status_code == 404
        assert client.post(
            "/api/print-lists/99999/items/from-card-manual",
            data={"card_key": dreepy["key"], "quantity": "1"},
            files={"file": ("hd.png", std, "image/png")},
        ).status_code == 404

        # 7) Export works with the manual HD uploads and produces the right page count.
        export = client.post(f"/api/decks/{deck_id}/export", json={"mode": "front"})
        assert export.status_code == 200, export.text
        assert export.json()["pages"] == 1 and export.json()["preflight"]["total_cards"] == 3


def test_clear_print_list_removes_all_items_but_keeps_cached_files(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        deck = client.post("/api/print-lists", json={"name": "待清空清单"}).json()
        deck_id = deck["id"]
        found = client.get("/api/cards/search?name=Dreepy&set_code=PRE&number=71").json()["results"][0]
        deck = client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": found["key"], "quantity": 2},
        ).json()
        cached_img = app_settings.data_dir / deck["items"][0]["image_url"].replace("/media/", "")
        assert cached_img.is_file()
        deck = client.post(
            f"/api/print-lists/{deck_id}/items/custom",
            data={"name": "自定义清空测试", "quantity": "1"},
            files={"file": ("custom.png", make_image_bytes(756, 1056, (9, 80, 160), fmt="PNG"), "image/png")},
        ).json()
        uploaded_img = app_settings.data_dir / deck["items"][1]["image_url"].replace("/media/", "")
        assert uploaded_img.is_file()
        assert len(deck["items"]) == 2 and deck["stats"]["total_cards"] == 3

        resp = client.delete(f"/api/print-lists/{deck_id}/items")
        assert resp.status_code == 200, resp.text
        cleared = resp.json()
        assert cleared["id"] == deck_id and cleared["name"] == "待清空清单"
        assert cleared["items"] == []
        assert cleared["stats"]["total_cards"] == 0 and cleared["stats"]["print_total"] == 0
        assert cleared["stats"]["manual_list"] is True and cleared["stats"]["warnings"] == []
        # Project itself remains and cached / uploaded image files are preserved.
        assert client.get(f"/api/decks/{deck_id}").json()["items"] == []
        assert cached_img.is_file() and uploaded_img.is_file()
        pre = client.post(f"/api/decks/{deck_id}/preflight?mode=front").json()
        assert pre["ok"] is False and any("没有需要打印的卡牌" in e for e in pre["errors"])

        # Idempotent when already empty; unknown project → 404.
        again = client.delete(f"/api/print-lists/{deck_id}/items")
        assert again.status_code == 200 and again.json()["items"] == []
        assert client.delete("/api/print-lists/99999/items").status_code == 404

        # The list can be filled again after clearing.
        deck = client.post(
            f"/api/print-lists/{deck_id}/items/from-card",
            json={"card_key": found["key"], "quantity": 1},
        ).json()
        assert len(deck["items"]) == 1 and deck["stats"]["total_cards"] == 1



def test_chinese_name_search_uses_reference_alias_fallback(app_settings):
    with fake_client(app_settings) as (client, server, provider):
        # The mock provider only knows English names, like the PokemonTCG API.
        # 1) Chinese name + matching English set code/number → alias keeps the filter.
        exact = client.get(
            "/api/cards/search?name=%E5%8F%8B%E5%A5%BD%E5%AE%9D%E8%8A%AC&set_code=tef&number=144"
        )
        assert exact.status_code == 200, exact.text
        exact = exact.json()
        assert exact["count"] == 1 and exact["alias"]["alias"] == "Buddy-Buddy Poffin"
        assert exact["alias"]["original"] == "友好宝芬"
        assert "友好宝芬" in exact["alias"]["note"] and "Buddy-Buddy Poffin" in exact["alias"]["note"]
        assert "未限定" not in exact["alias"]["note"]
        assert exact["query"] == {"name": "友好宝芬", "set_code": "TEF", "number": "144"}
        result = exact["results"][0]
        assert result["name"] == "Buddy-Buddy Poffin"
        assert result["set_code"] == "TEF" and result["card_number"] == "144"
        assert result["set_name"] == "Temporal Forces"
        assert result["image_url"].startswith("/media/cards/")
        assert result["dpi"] == pytest.approx(304.8, abs=0.5)
        assert exact["source"] == "fake"

        # 2) Chinese name + a Simplified-Chinese set code → alias retries without the code.
        loose = client.get(
            "/api/cards/search?name=%E5%8F%8B%E5%A5%BD%E5%AE%9D%E8%8A%AC&set_code=CSV9C&number=144"
        ).json()
        assert loose["count"] == 1 and loose["results"][0]["name"] == "Buddy-Buddy Poffin"
        assert "未限定" in loose["alias"]["note"]

        # 3) Name-only Chinese search (no code/number).
        direct = client.get("/api/cards/search?name=%E5%8F%8B%E5%A5%BD%E5%AE%9D%E8%8A%AC")  # 友好宝芬
        assert direct.status_code == 200, direct.text
        data = direct.json()
        assert data["count"] == 1
        assert data["alias"]["alias"] == "Buddy-Buddy Poffin"
        assert data["query"] == {"name": "友好宝芬", "set_code": "", "number": ""}
        assert data["results"][0]["name"] == "Buddy-Buddy Poffin"

        # 4) Alternate Chinese rendering "友友宝芬" maps to the same card; no duplicate download.
        alt = client.get("/api/cards/search?name=%E5%8F%8B%E5%8F%8B%E5%AE%9D%E8%8A%AC").json()
        assert alt["count"] == 1 and alt["results"][0]["name"] == "Buddy-Buddy Poffin"
        assert alt["alias"]["alias"] == "Buddy-Buddy Poffin"
        buddy_files = [p for p in app_settings.cards_dir.glob("*.jpg") if "sv5-144" in p.name]
        assert len(buddy_files) == 1

        # 5) Unknown Chinese name → no alias, empty result, no error.
        unknown = client.get("/api/cards/search?name=%E5%AE%8C%E5%85%A8%E4%B8%8D%E5%AD%98%E5%9C%A8%E7%9A%84%E5%8D%A1").json()
        assert unknown["count"] == 0 and unknown["alias"] is None and unknown["errors"] == []

        # 6) Ordinary English miss → alias stays None.
        miss = client.get("/api/cards/search?name=NoSuchCard").json()
        assert miss["count"] == 0 and miss["alias"] is None

        # 7) Non-Chinese exact lookup does not use an alias either.
        en = client.get("/api/cards/search?name=Buddy-Buddy%20Poffin").json()
        assert en["count"] == 1 and en["alias"] is None


def test_lan_host_allow_list_is_configurable(app_settings):
    # Desktop default: only loopback / localhost hosts are accepted.
    with offline_client(app_settings) as client:
        assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400
        assert client.get("/api/health", headers={"host": "192.168.1.50:8000"}).status_code == 400
        assert client.get("/api/health", headers={"host": "127.0.0.1:8000"}).status_code == 200

    # Docker default: "*" accepts LAN IPs / NAS hostnames.
    app_settings.allowed_hosts = ["*"]
    with offline_client(app_settings) as client:
        assert client.get("/api/health", headers={"host": "192.168.1.50:8000"}).status_code == 200
        assert client.get("/api/health", headers={"host": "nas.local:8080"}).status_code == 200

    # Stricter LAN deployment: only the listed NAS addresses are accepted.
    app_settings.allowed_hosts = ["192.168.1.50", "nas.local"]
    with offline_client(app_settings) as client:
        assert client.get("/api/health", headers={"host": "192.168.1.50:8000"}).status_code == 200
        assert client.get("/api/health", headers={"host": "nas.local"}).status_code == 200
        assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400
