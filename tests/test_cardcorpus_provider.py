from __future__ import annotations

import json
from collections import Counter

import httpx
import pytest

from app.config import Settings
from app.db import Database
from app.providers.base import CardQuery, ProviderUnavailableError
from app.providers.cardcorpus import (
    CardCorpusProvider,
    _collector_key,
    parse_pokeinvest_set_page,
    pokeinvest_slug,
)
from app.providers.service import CardService
from tests.conftest import make_image_bytes

HD_IMAGE_BASE = (
    "https://pokeinvest-japanese-card-images.nyc3.cdn.digitaloceanspaces.com/mirror/p"
)
CORPUS_IMAGE_BASE = "https://img.cardcorpus.com/s1"

CARDS_PAYLOAD = {
    "catalog": "zh-hans",
    "cardCount": 7,
    "cards": [
        {
            "set": "zh-hans/blade-awakening",
            "id": "177",
            "name": "友好宝芬",
            "englishName": "Buddy-Buddy Poffin",
            "number": {"printed": "177/204", "short": "177"},
            "cardType": "trainer",
            "language": "zh-Hans",
            "released": {"date": "2026-01-16"},
            "picture": {"front": {"image": "pic177"}},
        },
        {
            "set": "zh-hans/blade-awakening",
            "id": "258",
            "name": "友好宝芬",
            "englishName": "Buddy-Buddy Poffin",
            "number": {"printed": "258/204", "short": "258"},
            "cardType": "trainer",
            "released": {"date": "2026-01-16"},
            "picture": {"front": {"image": "pic258"}},
        },
        {
            "set": "zh-hans/terastal-gathering",
            "id": "167",
            "name": "友好宝芬",
            "englishName": "Buddy-Buddy Poffin",
            "number": {"printed": "167/208", "short": "167"},
            "cardType": "trainer",
            "released": {"date": "2026-06-12"},
            "picture": {"front": {"image": "pic167"}},
        },
        {
            "set": "zh-hans/blade-awakening",
            "id": "001",
            "name": "蔓藤怪",
            "englishName": "Tangela",
            "number": {"printed": "001/204", "short": "1"},
            "cardType": "pokemon",
            "released": {"date": "2026-01-16"},
            "picture": {"front": {"image": "pic001"}},
        },
        {
            "set": "zh-hans/sv-chinese-promos",
            "id": "017",
            "name": "皮卡丘",
            "englishName": "Pikachu",
            "number": {"printed": "017/SV-P", "short": "17"},
            "cardType": "pokemon",
            "released": {"date": "2025-03-21"},
            "picture": {"front": {"image": "pic017"}},
        },
        {
            "set": "zh-hans/no-code-set",
            "id": "5",
            "name": "没有系列代码的卡",
            "englishName": "No Code Card",
            "number": {"printed": "005/010", "short": "5"},
            "cardType": "energy",
            "released": {"date": "2024-01-01"},
            "picture": {"front": {"image": "pic005"}},
        },
    ],
}

SETS_PAYLOAD = {
    "catalog": "zh-hans",
    "setCount": 4,
    "sets": [
        {
            "id": "zh-hans/blade-awakening",
            "name": "利刃猛醒",
            "englishName": "Blade Awakening",
            "code": "CSV7C",
            "type": "expansion",
        },
        {
            "id": "zh-hans/terastal-gathering",
            "name": "太晶集结",
            "englishName": "Terastal Gathering",
            "code": "CSV9C",
            "type": "expansion",
        },
        {
            "id": "zh-hans/sv-chinese-promos",
            "name": "朱&紫 特典卡",
            "englishName": "SV Promos",
            "code": "SV-P",
            "type": "promo",
        },
        {"id": "zh-hans/no-code-set", "name": "无代码系列", "code": "", "type": "box"},
    ],
}

CSV7C_HTML = """
<html><body><table><tbody>
<tr class="border-b">
  <td><a href="/card/chinese-csv7c/buddy-buddy-poffin-177-poke-ball-na"><img src="https://cdn.test/mirror/p/variant177/240.jpg" alt="Buddy-Buddy Poffin #177"></a></td>
  <td class="px-4 py-1.5 text-gray-500 whitespace-nowrap">177</td>
  <td class="px-4 py-1.5"><a href="/card/chinese-csv7c/buddy-buddy-poffin-177-poke-ball-na">Poffin</a></td>
  <td class="px-4 py-1.5 text-right text-gray-300 whitespace-nowrap">$3.00</td>
</tr>
<tr class="border-b">
  <td><a href="/card/chinese-csv7c/buddy-buddy-poffin-177-na"><img src="https://cdn.test/mirror/p/hd177/240.jpg" alt="Buddy-Buddy Poffin #177"></a></td>
  <td class="px-4 py-1.5 text-gray-500 whitespace-nowrap">177</td>
  <td class="px-4 py-1.5"><a href="/card/chinese-csv7c/buddy-buddy-poffin-177-na">Buddy-Buddy Poffin</a></td>
  <td class="px-4 py-1.5 text-right text-gray-300 whitespace-nowrap">$1.00</td>
</tr>
<tr class="border-b">
  <td><a href="/card/chinese-csv7c/tangela-1-na"><img src="https://cdn.test/mirror/p/hd001/240.jpg" alt="Tangela #1"></a></td>
  <td class="px-4 py-1.5 text-gray-500 whitespace-nowrap">1</td>
  <td class="px-4 py-1.5"><a href="/card/chinese-csv7c/tangela-1-na">Tangela</a></td>
  <td class="px-4 py-1.5 text-right text-gray-300 whitespace-nowrap">$0.10</td>
</tr>
</tbody></table></body></html>
"""

CSV9C_HTML = """
<html><body><div class="grid">
  <a href="/card/chinese-csv9c/buddy-buddy-poffin-167-na" class="block">
    <div><img src="/static/images/placeholder-card.png"
              data-src="https://cdn.test/mirror/p/hd167/240.jpg"
              alt="Buddy-Buddy Poffin #167 from Chinese CSV9C Pokémon card set"></div>
  </a>
</div></body></html>
"""

PROMO_HTML = """
<html><body><table><tbody>
<tr>
  <td><a href="/card/chinese-promo/pikachu-17sv-p-na"><img src="https://cdn.test/mirror/p/hd17svp/240.jpg" alt="Pikachu #17/SV-P"></a></td>
  <td class="px-4 py-1.5 text-gray-500 whitespace-nowrap">17/SV-P</td>
  <td class="px-4 py-1.5"><a href="/card/chinese-promo/pikachu-17sv-p-na">Pikachu</a></td>
  <td class="px-4 py-1.5 text-right text-gray-300 whitespace-nowrap">$5.00</td>
</tr>
</tbody></table></body></html>
"""


class FakeWeb:
    def __init__(
        self,
        *,
        pokeinvest_fail: bool = False,
        pokeinvest_challenge: bool = False,
        catalog_fail: bool = False,
    ):
        self.pokeinvest_fail = pokeinvest_fail
        self.pokeinvest_challenge = pokeinvest_challenge
        self.catalog_fail = catalog_fail
        self.calls: Counter[str] = Counter()
        self.urls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.urls.append(url)
        if url.endswith("/cards/zh-hans.json"):
            self.calls["cards"] += 1
            if self.catalog_fail:
                return httpx.Response(503, text="unavailable")
            return httpx.Response(200, json=CARDS_PAYLOAD)
        if url.endswith("/sets/zh-hans.json"):
            self.calls["sets"] += 1
            if self.catalog_fail:
                return httpx.Response(503, text="unavailable")
            return httpx.Response(200, json=SETS_PAYLOAD)
        if "/set/chinese-" in url:
            self.calls["pokeinvest"] += 1
            if self.pokeinvest_fail:
                return httpx.Response(503, text="unavailable")
            if self.pokeinvest_challenge:
                return httpx.Response(
                    200,
                    text="<html><head><title>Just a moment...</title></head>"
                    "<body>challenges.cloudflare.com</body></html>",
                )
            slug = url.rsplit("/set/", 1)[-1]
            if slug == "chinese-csv7c":
                return httpx.Response(200, text=CSV7C_HTML)
            if slug == "chinese-csv9c":
                return httpx.Response(200, text=CSV9C_HTML)
            if slug == "chinese-promo":
                return httpx.Response(200, text=PROMO_HTML)
            return httpx.Response(404, text="not found")
        return httpx.Response(404, text="not found")


def make_provider(tmp_path, web: FakeWeb, **overrides) -> CardCorpusProvider:
    kwargs = dict(
        cache_dir=tmp_path / "cache",
        client=httpx.Client(transport=httpx.MockTransport(web)),
        min_interval=0.0,
        max_retries=0,
        timeout=2.0,
        sleep_fn=lambda _seconds: None,
    )
    kwargs.update(overrides)
    return CardCorpusProvider(**kwargs)


# --------------------------------------------------------------------- helpers
def test_collector_key_normalisation():
    assert _collector_key("177/204") == "177"
    assert _collector_key("017/204") == "17"
    assert _collector_key("017/SV-P") == "17/SV-P"
    assert _collector_key("17/sv-p") == "17/SV-P"
    assert _collector_key("0403/07") == "403"
    assert _collector_key("001/30th-P") == "1/30TH-P"


def test_pokeinvest_slug_mapping():
    assert pokeinvest_slug("CSV7C") == "chinese-csv7c"
    assert pokeinvest_slug("CSV10.5C") == "chinese-csv105c"
    assert pokeinvest_slug("CSM1.5C") == "chinese-csm15c"
    assert pokeinvest_slug("CS1aC") == "chinese-cs1ac"
    assert pokeinvest_slug("CBB1C") == "chinese-gem-pack"
    assert pokeinvest_slug("CBB3C") == "chinese-gem-pack-3"
    assert pokeinvest_slug("SV-P") == "chinese-promo"
    assert pokeinvest_slug("30th-P") == "chinese-promo"
    assert pokeinvest_slug("151C") == "chinese-151-collect"
    assert pokeinvest_slug("30thC") == "chinese-30th-celebration"
    assert pokeinvest_slug("30thDC") == "chinese-30th-celebration"
    assert pokeinvest_slug("") is None


def test_parse_pokeinvest_set_page_prefers_standard_print_over_variant():
    mapping = parse_pokeinvest_set_page(CSV7C_HTML, "chinese-csv7c")
    assert mapping["177"] == "hd177"
    assert mapping["1"] == "hd001"


def test_parse_pokeinvest_set_page_reads_grid_lazy_images():
    mapping = parse_pokeinvest_set_page(CSV9C_HTML, "chinese-csv9c")
    assert mapping == {"167": "hd167"}


def test_parse_pokeinvest_set_page_reads_promo_numbers():
    mapping = parse_pokeinvest_set_page(PROMO_HTML, "chinese-promo")
    assert mapping == {"17/SV-P": "hd17svp"}


# ---------------------------------------------------------------------- search
def test_search_chinese_name_returns_simplified_chinese_cards_with_hd_images(tmp_path):
    web = FakeWeb()
    provider = make_provider(tmp_path, web)

    cards = provider.search(CardQuery(name="友好宝芬"))
    assert len(cards) == 3
    assert all(c.name == "友好宝芬" for c in cards)
    assert all(c.language == "简体中文" and c.language_code == "zh-CN" for c in cards)
    assert all(c.source == "cardcorpus" for c in cards)

    by_code = {c.set_code: c for c in cards}
    assert set(by_code) == {"CSV7C", "CSV9C"}

    csv7 = [c for c in cards if c.set_code == "CSV7C" and c.card_number == "177/204"][0]
    assert csv7.card_id == "zh-hans/blade-awakening/177"
    assert csv7.set_name == "利刃猛醒"
    assert csv7.supertype == "Trainer"
    assert csv7.image_large == f"{HD_IMAGE_BASE}/hd177/1600.jpg"
    assert csv7.image_small == f"{CORPUS_IMAGE_BASE}/480/pic177.avif"
    # If the HD mirror ever fails the CardCorpus image is tried automatically.
    assert csv7.image_fallbacks == [
        f"{CORPUS_IMAGE_BASE}/960/pic177.avif",
        f"{CORPUS_IMAGE_BASE}/480/pic177.avif",
    ]

    # CSV9C was only present in a lazy-loaded image grid.
    csv9 = [c for c in cards if c.set_code == "CSV9C"][0]
    assert csv9.card_number == "167/208"
    assert csv9.image_large == f"{HD_IMAGE_BASE}/hd167/1600.jpg"


def test_search_by_english_name_returns_chinese_prints(tmp_path):
    provider = make_provider(tmp_path, FakeWeb())
    cards = provider.search(CardQuery(name="Buddy-Buddy Poffin"))
    assert len(cards) == 3
    assert {c.name for c in cards} == {"友好宝芬"}
    assert {c.language for c in cards} == {"简体中文"}


def test_search_partial_name_code_number_and_promo_filters(tmp_path):
    provider = make_provider(tmp_path, FakeWeb())

    partial = provider.search(CardQuery(name="宝芬"))
    assert len(partial) == 3 and all("宝芬" in c.name for c in partial)

    exact = provider.search(CardQuery(name="友好宝芬", set_code="csv7c", number="177"))
    assert len(exact) == 1
    assert exact[0].card_number == "177/204" and exact[0].set_code == "CSV7C"

    by_set_name = provider.search(CardQuery(set_code="利刃猛醒", number="001"))
    assert len(by_set_name) == 1
    assert by_set_name[0].name == "蔓藤怪"
    assert by_set_name[0].supertype == "Pokémon"

    promo = provider.search(CardQuery(name="皮卡丘", set_code="SV-P", number="017/SV-P"))
    assert len(promo) == 1
    assert promo[0].card_id == "zh-hans/sv-chinese-promos/017"
    assert promo[0].image_large == f"{HD_IMAGE_BASE}/hd17svp/1600.jpg"

    miss = provider.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="288"))
    assert miss == []


def test_search_without_hd_images_uses_cardcorpus_avif(tmp_path):
    provider = make_provider(tmp_path, FakeWeb(), hd_images=False)
    cards = provider.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="177"))
    assert len(cards) == 1
    card = cards[0]
    assert card.image_large == f"{CORPUS_IMAGE_BASE}/960/pic177.avif"
    assert card.image_small == f"{CORPUS_IMAGE_BASE}/480/pic177.avif"
    assert card.image_fallbacks == [f"{CORPUS_IMAGE_BASE}/480/pic177.avif"]


def test_search_falls_back_when_pokeinvest_is_unavailable_and_opens_circuit(tmp_path):
    web = FakeWeb(pokeinvest_fail=True)
    provider = make_provider(tmp_path, web)
    first = provider.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="177"))
    assert len(first) == 1
    assert first[0].image_large == f"{CORPUS_IMAGE_BASE}/960/pic177.avif"

    calls_after_failure = web.calls["pokeinvest"]
    second = provider.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="177"))
    assert len(second) == 1
    # Circuit breaker: no extra PokeInvest request while the site is marked down.
    assert web.calls["pokeinvest"] == calls_after_failure


def test_pokeinvest_challenge_page_falls_back_and_is_not_cached(tmp_path):
    web = FakeWeb(pokeinvest_challenge=True)
    provider = make_provider(tmp_path, web)
    cards = provider.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="177"))
    assert len(cards) == 1
    assert cards[0].image_large == f"{CORPUS_IMAGE_BASE}/960/pic177.avif"
    assert web.calls["pokeinvest"] == 1
    assert not (tmp_path / "cache" / "pokeinvest" / "chinese-csv7c.json").exists()
    # Circuit breaker prevents hammering the challenge page on the next search.
    provider.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="177"))
    assert web.calls["pokeinvest"] == 1


# ---------------------------------------------------------------------- cache
def test_catalog_is_cached_in_memory_and_on_disk(tmp_path):
    web = FakeWeb()
    provider = make_provider(tmp_path, web)
    assert len(provider.search(CardQuery(name="友好宝芬"))) == 3
    assert len(provider.search(CardQuery(name="皮卡丘"))) == 1
    assert web.calls["cards"] == 1 and web.calls["sets"] == 1

    # A fresh provider instance reuses the on-disk catalogue without network.
    second_web = FakeWeb(catalog_fail=True)
    second = make_provider(tmp_path, second_web)
    cards = second.search(CardQuery(name="友好宝芬"))
    assert len(cards) == 3
    assert second_web.calls["cards"] == 0 and second_web.calls["sets"] == 0


def test_catalog_network_failure_without_cache_raises(tmp_path):
    provider = make_provider(tmp_path, FakeWeb(catalog_fail=True))
    with pytest.raises(ProviderUnavailableError):
        provider.search(CardQuery(name="友好宝芬"))


def test_pokeinvest_set_page_is_fetched_once_per_set(tmp_path):
    web = FakeWeb()
    provider = make_provider(tmp_path, web)
    provider.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="177"))
    provider.search(CardQuery(name="蔓藤怪", set_code="CSV7C", number="1"))
    assert web.calls["pokeinvest"] == 1


# ------------------------------------------------------------------ integration
def test_cardcorpus_provider_through_card_service(tmp_path):
    settings = Settings(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        output_dir=tmp_path / "output",
        enable_online=True,
        cardcorpus_min_interval=0.0,
        http_max_retries=0,
        http_timeout=2.0,
    )
    settings.ensure_dirs()
    db = Database(settings.db_url)
    db.init_db()
    web = FakeWeb()
    provider = make_provider(tmp_path, web)
    hd_image = make_image_bytes(733, 1024, (220, 130, 40))
    images = {f"{HD_IMAGE_BASE}/hd177/1600.jpg": hd_image}

    def image_handler(request: httpx.Request) -> httpx.Response:
        payload = images.get(str(request.url))
        if payload is None:
            return httpx.Response(404)
        return httpx.Response(200, content=payload, headers={"Content-Type": "image/jpeg"})

    service = CardService(
        settings,
        db,
        providers=[provider],
        download_client=httpx.Client(transport=httpx.MockTransport(image_handler)),
        sleep_fn=lambda _seconds: None,
    )
    try:
        result = service.search(CardQuery(name="友好宝芬", set_code="CSV7C", number="177"))
        assert result.source == "cardcorpus"
        assert len(result.cards) == 1
        card = result.cards[0]
        assert card.name == "友好宝芬"
        assert card.image_local_path and card.image_local_path.endswith(".jpg")
        assert (settings.data_dir / card.image_local_path).is_file()
        assert result.errors == []
    finally:
        service.close()
        db.dispose()
