from __future__ import annotations

import io
from pathlib import Path

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.config import Settings
from app.db import Card, Database
from app.image_utils import (
    ImageValidationError,
    inspect_image_bytes,
    media_url,
    read_upload_limited,
    validate_upload_metadata,
)
from app.providers.base import (
    CardData,
    CardDataProvider,
    CardQuery,
    ImageDownloadError,
    ProviderUnavailableError,
)
from app.providers.local import LocalProvider
from app.providers.pokemontcg import PokemonTCGProvider
from app.providers.scrydex import ScrydexProvider
from app.providers.service import CardService, card_to_dict
from tests.conftest import make_image_bytes

IMG_LARGE = "https://images.example.test/cards/latias_large.jpg"
IMG_SMALL = "https://images.example.test/cards/latias_small.jpg"


class FakeProvider(CardDataProvider):
    def __init__(self, name="fake", cards=None, error: Exception | None = None, label=None):
        self.name = name
        self.label = label or name
        self.cards = list(cards or [])
        self.error = error
        self.calls: list[CardQuery] = []

    def is_configured(self) -> bool:
        return True

    def search(self, query: CardQuery) -> list[CardData]:
        self.calls.append(query)
        if self.error is not None:
            raise self.error
        return list(self.cards)


def latias(**overrides) -> CardData:
    values = dict(
        card_id="sv8-76",
        name="Latias ex",
        set_id="sv8",
        set_name="Surging Sparks",
        set_code="SSP",
        card_number="76",
        language="English",
        language_code="EN",
        image_small=IMG_SMALL,
        image_large=IMG_LARGE,
        supertype="Pokémon",
        source="fake",
    )
    values.update(overrides)
    return CardData(**values)


class ImageServer:
    def __init__(self, payloads: dict[str, bytes | int | Exception]):
        self.payloads = payloads
        self.urls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.urls.append(url)
        outcome = self.payloads.get(url, 404)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, int):
            return httpx.Response(outcome)
        return httpx.Response(200, content=outcome, headers={"Content-Type": "image/jpeg"})


def make_service(settings: Settings, db: Database, providers, payloads=None):
    server = ImageServer(payloads or {IMG_LARGE: make_image_bytes(), IMG_SMALL: make_image_bytes(400, 560, (0, 0, 255))})
    client = httpx.Client(transport=httpx.MockTransport(server))
    service = CardService(
        settings, db, providers=providers, download_client=client, sleep_fn=lambda s: None
    )
    return service, server, client


# ---------------------------------------------------------------- basic search
def test_search_downloads_image_to_cache_and_stores_card(tmp_settings, database):
    provider = FakeProvider(cards=[latias()])
    service, server, _ = make_service(tmp_settings, database, [provider])

    result = service.search(CardQuery(set_code="SSP", number="76"))
    assert result.cached is False
    assert result.source == "fake"
    assert result.errors == []
    assert len(result.cards) == 1
    card = result.cards[0]
    assert card.id is not None
    assert card.image_local_path and card.image_local_path.startswith("cards/")
    saved = tmp_settings.data_dir / card.image_local_path
    assert saved.is_file()
    assert Image.open(saved).size == (744, 1039)
    # High-resolution (large) image is preferred, and its URL comes from the provider.
    assert server.urls == [IMG_LARGE]

    with database.session() as session:
        row = session.scalar(select(Card).where(Card.card_id == "sv8-76"))
        assert row is not None
        assert row.source == "fake"
        assert row.set_code == "SSP"
        assert row.image_local_path == card.image_local_path
        assert row.image_large == IMG_LARGE
        assert row.last_updated is not None

    data = card_to_dict(card, tmp_settings)
    assert data["key"] == "fake:sv8-76"
    assert data["image_url"] == "/media/" + card.image_local_path
    assert data["local_image"] is True
    assert (data["image_width"], data["image_height"]) == (744, 1039)


def test_cache_hit_skips_network_and_force_refresh_reuses_image(tmp_settings, database):
    provider = FakeProvider(cards=[latias()])
    service, server, _ = make_service(tmp_settings, database, [provider])

    first = service.search(CardQuery(set_code="SSP", number="76"))
    assert first.cached is False
    assert len(provider.calls) == 1
    assert len(server.urls) == 1

    second = service.search(CardQuery(set_code="SSP", number="76"))
    assert second.cached is True
    assert second.source == "cache"
    assert len(second.cards) == 1 and second.cards[0].image_local_path == first.cards[0].image_local_path
    assert len(provider.calls) == 1, "cache hit must not call the online provider"
    assert len(server.urls) == 1

    third = service.search(CardQuery(set_code="SSP", number="76"), force_refresh=True)
    assert third.cached is False
    assert len(provider.calls) == 2
    # Same card must not be downloaded twice.
    assert len(server.urls) == 1
    files = list(tmp_settings.cards_dir.iterdir())
    assert len(files) == 1
    assert third.cards[0].image_local_path == first.cards[0].image_local_path


def test_falls_back_to_small_image_when_large_is_missing(tmp_settings, database):
    payloads = {IMG_SMALL: make_image_bytes(400, 560, (0, 0, 255))}
    provider = FakeProvider(cards=[latias(image_large="")])
    service, server, _ = make_service(tmp_settings, database, [provider], payloads)
    result = service.search(CardQuery(set_code="SSP", number="76"))
    assert result.cards[0].image_local_path
    assert server.urls == [IMG_SMALL]


def test_card_without_image_url_is_reported_not_fabricated(tmp_settings, database):
    provider = FakeProvider(cards=[latias(image_large="", image_small="")])
    service, server, _ = make_service(tmp_settings, database, [provider], {})
    result = service.search(CardQuery(set_code="SSP", number="76"))
    assert len(result.cards) == 1
    assert result.cards[0].image_local_path is None
    assert server.urls == []
    assert any("没有可用的图片地址" in e for e in result.errors)


def test_external_image_url_is_rejected(tmp_settings, database):
    provider = FakeProvider(cards=[latias(image_large="card://sv8-76", image_small="")])
    service, server, _ = make_service(tmp_settings, database, [provider], {})
    result = service.search(CardQuery(set_code="SSP", number="76"))
    assert result.cards[0].image_local_path is None
    assert server.urls == []


def test_image_404_is_reported_and_card_stays_without_local_image(tmp_settings, database):
    provider = FakeProvider(cards=[latias()])
    service, server, _ = make_service(tmp_settings, database, [provider], {IMG_LARGE: 404})
    result = service.search(CardQuery(set_code="SSP", number="76"))
    assert len(result.cards) == 1
    assert result.cards[0].image_local_path is None
    assert any("404" in e for e in result.errors)
    assert list(tmp_settings.cards_dir.iterdir()) == []


def test_invalid_image_bytes_are_rejected(tmp_settings, database):
    provider = FakeProvider(cards=[latias()])
    service, server, _ = make_service(tmp_settings, database, [provider], {IMG_LARGE: b"<html>not an image</html>"})
    result = service.search(CardQuery(set_code="SSP", number="76"))
    assert result.cards[0].image_local_path is None
    assert any("图片" in e for e in result.errors)
    assert list(tmp_settings.cards_dir.iterdir()) == []


def test_oversized_pixel_image_is_rejected(tmp_settings, database):
    settings = tmp_settings
    settings.max_image_pixels = 100_000
    provider = FakeProvider(cards=[latias()])
    service, server, _ = make_service(settings, database, [provider])
    result = service.search(CardQuery(set_code="SSP", number="76"))
    assert result.cards[0].image_local_path is None
    assert any("像素总量过大" in e for e in result.errors)


def test_webp_download_is_converted_to_jpeg(tmp_settings, database):
    webp = make_image_bytes(744, 1039, (20, 120, 60), fmt="WEBP")
    provider = FakeProvider(cards=[latias()])
    service, server, _ = make_service(tmp_settings, database, [provider], {IMG_LARGE: webp})
    result = service.search(CardQuery(set_code="SSP", number="76"))
    rel = result.cards[0].image_local_path
    assert rel and rel.endswith(".jpg")
    with Image.open(tmp_settings.data_dir / rel) as image:
        assert image.format == "JPEG"
        assert image.size == (744, 1039)


def test_image_download_falls_back_to_provider_fallback_url(tmp_settings, database):
    fallback_url = "https://images.example.test/cards/latias_corpus.avif"
    provider = FakeProvider(cards=[latias(image_fallbacks=[fallback_url])])
    service, server, _ = make_service(
        tmp_settings,
        database,
        [provider],
        {IMG_LARGE: 404, fallback_url: make_image_bytes(733, 1024, (12, 34, 56))},
    )
    result = service.search(CardQuery(set_code="SSP", number="76"))
    card = result.cards[0]
    assert card.image_local_path and card.image_local_path.endswith(".jpg")
    assert server.urls == [IMG_LARGE, fallback_url]
    assert result.errors == []
    with Image.open(tmp_settings.data_dir / card.image_local_path) as image:
        assert image.size == (733, 1024)


# --------------------------------------------------------------- offline & errors
def test_online_failure_falls_back_to_cached_cards(tmp_settings, database):
    provider = FakeProvider(cards=[latias()])
    service, server, _ = make_service(tmp_settings, database, [provider])
    first = service.search(CardQuery(set_code="SSP", number="76"))
    cached_rel = first.cards[0].image_local_path

    provider.error = ProviderUnavailableError("连接失败：离线")
    result = service.search(CardQuery(set_code="SSP", number="76"), force_refresh=True)
    assert result.cached is True
    assert result.source == "cache"
    assert len(result.cards) == 1
    assert result.cards[0].image_local_path == cached_rel
    assert any("fake" in e and "离线" in e for e in result.errors)

    # Circuit breaker: subsequent searches do not hammer the dead provider.
    calls_after_failure = len(provider.calls)
    result2 = service.search(CardQuery(set_code="SSP", number="76"), force_refresh=True)
    assert len(provider.calls) == calls_after_failure
    assert len(result2.cards) == 1
    assert any("暂时跳过" in e for e in result2.errors)


def test_provider_priority_and_fallback_to_second_provider(tmp_settings, database):
    first = FakeProvider(name="scrydex", error=ProviderUnavailableError("超时"))
    second = FakeProvider(
        name="pokemontcg",
        cards=[latias(source="pokemontcg", card_id="sv8-76-ptcg")],
    )
    service, server, _ = make_service(tmp_settings, database, [first, second], {IMG_LARGE: 404})
    result = service.search(CardQuery(name="Latias ex"))
    assert result.source == "pokemontcg"
    assert len(first.calls) == 1 and len(second.calls) == 1
    assert any("scrydex" in e for e in result.errors)

    # When the first provider succeeds the second one is not consulted.
    first.error = None
    first.cards = [latias()]
    second.calls.clear()
    service._provider_cooldown.clear()
    result2 = service.search(CardQuery(set_code="SSP", number="76"), force_refresh=True)
    assert result2.source == "scrydex"
    assert second.calls == []


def test_no_online_providers_uses_local_cache_only(tmp_settings, database):
    service = CardService(tmp_settings, database, providers=[], download_client=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(404))
    ))
    result = service.search(CardQuery(name="Latias ex"))
    assert result.cards == []
    assert any("未启用在线数据源" in e for e in result.errors)


def test_default_providers_respect_credentials_and_online_switch(tmp_settings, database):
    tmp_settings.enable_online = True
    tmp_settings.scrydex_api_key = ""
    tmp_settings.scrydex_team_id = ""
    providers = CardService._build_default_providers(tmp_settings)
    # Simplified Chinese catalogue comes first, then the English fallbacks.
    assert [p.name for p in providers] == ["cardcorpus", "pokemontcg"]

    tmp_settings.scrydex_api_key = "k"
    tmp_settings.scrydex_team_id = "t"
    providers = CardService._build_default_providers(tmp_settings)
    assert [p.name for p in providers] == ["cardcorpus", "scrydex", "pokemontcg"]
    status = CardService(tmp_settings, database, providers=providers).provider_status()
    assert status["scrydex_configured"] is True
    assert status["cardcorpus_configured"] is True
    assert "secret" not in str(status) and "k" not in [p["name"] for p in status["providers"]]

    tmp_settings.cardcorpus_enabled = False
    providers = CardService._build_default_providers(tmp_settings)
    assert [p.name for p in providers] == ["scrydex", "pokemontcg"]

    tmp_settings.enable_online = False
    assert CardService._build_default_providers(tmp_settings) == []


def test_service_filters_out_online_providers_when_online_disabled(tmp_settings, database):
    tmp_settings.enable_online = False
    service, server, client = make_service(
        tmp_settings, database, [FakeProvider(cards=[latias()])]
    )
    try:
        result = service.search(CardQuery(name="Latias ex"))
        assert result.cards == []
        assert service.online_providers == []
    finally:
        client.close()


# ------------------------------------------------------------------ integrations
def test_matcher_with_service_confirms_unique_and_flags_multiple(tmp_settings, database):
    from app.card_matcher import CardMatcher, STATUS_AMBIGUOUS, STATUS_MATCHED

    english = latias()
    japanese = latias(
        card_id="sv8-76-ja",
        name="ラティアスex",
        language="Japanese",
        language_code="JA",
        image_large="https://images.example.test/cards/latias_ja.jpg",
    )
    provider = FakeProvider(cards=[english, japanese])
    payloads = {
        IMG_LARGE: make_image_bytes(),
        "https://images.example.test/cards/latias_ja.jpg": make_image_bytes(744, 1039, (10, 10, 120)),
    }
    service, server, _ = make_service(tmp_settings, database, [provider], payloads)
    matcher = CardMatcher(service.search)

    outcome = matcher.match("Latias ex", "SSP", "76")
    assert outcome.status == STATUS_AMBIGUOUS
    assert len(outcome.candidates) == 2
    assert all(c.image_local_path for c in outcome.candidates)

    # Only English matches by name, but code+number has two candidates → user confirms.
    only_english = FakeProvider(cards=[english])
    db2 = Database(f"sqlite:///{(tmp_settings.data_dir / 'second.db').as_posix()}")
    db2.init_db()
    try:
        service2, _, _ = make_service(tmp_settings, db2, [only_english])
        outcome2 = CardMatcher(service2.search).match("Latias ex", "SSP", "76")
        assert outcome2.status == STATUS_MATCHED
        assert outcome2.candidates[0].name == "Latias ex"
    finally:
        db2.dispose()


# ------------------------------------------------------------------ manual files
def test_save_manual_image_and_back_image_are_sanitized(tmp_settings, database):
    service, _, _ = make_service(tmp_settings, database, [])
    png = make_image_bytes(800, 1100, (10, 200, 30), fmt="PNG")
    info = service.save_manual_image(png)
    assert info["path"].startswith("uploads/manual_") and info["path"].endswith(".jpg")
    assert info["url"].startswith("/media/uploads/manual_")
    assert (info["width"], info["height"]) == (800, 1100)
    saved = tmp_settings.data_dir / info["path"]
    assert saved.is_file()
    with Image.open(saved) as image:
        assert image.format == "JPEG"
        assert image.size == (800, 1100)

    back = service.save_back_image(png)
    assert back["path"].startswith("back/back_") and back["path"].endswith(".jpg")
    assert (tmp_settings.data_dir / back["path"]).is_file()


def test_save_manual_image_rejects_non_image(tmp_settings, database):
    service, _, _ = make_service(tmp_settings, database, [])
    with pytest.raises(ImageValidationError):
        service.save_manual_image(b"<script>alert(1)</script>")


def test_upload_helpers_validate_type_size_and_dimensions():
    with pytest.raises(ImageValidationError):
        validate_upload_metadata("evil.svg", "image/svg+xml")
    with pytest.raises(ImageValidationError):
        validate_upload_metadata("evil.exe", "application/octet-stream")
    with pytest.raises(ImageValidationError):
        validate_upload_metadata("ok.png", "text/html")
    validate_upload_metadata("ok.PNG", "image/png")
    validate_upload_metadata("photo.jpeg", None)
    validate_upload_metadata("pic.webp", "image/webp")

    with pytest.raises(ImageValidationError):
        read_upload_limited(io.BytesIO(b"x" * 2048), 1024)
    assert read_upload_limited(io.BytesIO(b"abc"), 1024) == b"abc"
    with pytest.raises(ImageValidationError):
        read_upload_limited(io.BytesIO(b""), 1024)

    info = inspect_image_bytes(make_image_bytes(100, 140))
    assert (info.format, info.width, info.height) == ("JPEG", 100, 140)
    with pytest.raises(ImageValidationError):
        inspect_image_bytes(make_image_bytes(100, 140), max_pixels=100)
    with pytest.raises(ImageValidationError):
        inspect_image_bytes(b"GIF89a" + b"\x00" * 100)
    with pytest.raises(ImageValidationError):
        inspect_image_bytes(b"")


def test_media_url_only_maps_safe_image_folders(tmp_settings):
    assert media_url("cards/a.jpg") == "/media/cards/a.jpg"
    assert media_url("uploads/b.jpg") == "/media/uploads/b.jpg"
    assert media_url("back/c.jpg") == "/media/back/c.jpg"
    assert media_url("cards/../pokeprint.db") is None
    assert media_url("../secret.jpg") is None
    assert media_url("decks/deck.json") is None
    assert media_url(None) is None
