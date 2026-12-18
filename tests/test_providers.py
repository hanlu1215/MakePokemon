from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.db import Card, Database
from app.providers.base import (
    CardData,
    CardQuery,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderUnavailableError,
)
from app.providers.local import LocalProvider
from app.providers.pokemontcg import PokemonTCGProvider
from app.providers.scrydex import ScrydexProvider


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _scrydex_card(
    card_id="sv8-76",
    name="Latias ex",
    number="76",
    code="SSP",
    exp_id="sv8",
    exp_name="Surging Sparks",
    language="English",
    language_code="EN",
    image_large="https://images.scrydex.test/pokemon/sv8-76/large",
    image_small="https://images.scrydex.test/pokemon/sv8-76/small",
):
    return {
        "id": card_id,
        "name": name,
        "supertype": "Pokémon",
        "number": number,
        "language": language,
        "language_code": language_code,
        "images": [
            {"type": "front", "small": image_small, "medium": "", "large": image_large},
            {"type": "back", "small": "https://images.scrydex.test/back/small", "large": "https://images.scrydex.test/back/large"},
        ],
        "expansion": {
            "id": exp_id,
            "name": exp_name,
            "series": "Scarlet & Violet",
            "language": language,
            "language_code": language_code,
            "code": code,
        },
    }


def test_scrydex_not_configured():
    provider = ScrydexProvider(api_key="", team_id="")
    assert provider.is_configured() is False
    with pytest.raises(ProviderAuthError):
        provider.search(CardQuery(name="Latias ex"))


def test_scrydex_requires_both_key_and_team_id():
    assert ScrydexProvider(api_key="k", team_id="").is_configured() is False
    assert ScrydexProvider(api_key="", team_id="t").is_configured() is False
    assert ScrydexProvider(api_key="k", team_id="t").is_configured() is True


def test_scrydex_card_mapping_uses_api_image_urls_verbatim():
    card = ScrydexProvider._parse_card(_scrydex_card())
    assert card is not None
    assert card.card_id == "sv8-76"
    assert card.name == "Latias ex"
    assert card.set_id == "sv8"
    assert card.set_name == "Surging Sparks"
    assert card.set_code == "SSP"
    assert card.card_number == "76"
    assert card.language == "English"
    assert card.language_code == "EN"
    assert card.image_large == "https://images.scrydex.test/pokemon/sv8-76/large"
    assert card.image_small == "https://images.scrydex.test/pokemon/sv8-76/small"
    assert card.supertype == "Pokémon"
    assert card.source == "scrydex"


def test_scrydex_mapping_falls_back_and_rejects_non_http_images():
    row = _scrydex_card(image_large="", image_small="https://images.scrydex.test/small")
    card = ScrydexProvider._parse_card(row)
    assert card.image_large == "https://images.scrydex.test/small"
    assert card.image_small == "https://images.scrydex.test/small"

    row = _scrydex_card(image_large="sv8-76/large", image_small="/relative.png")
    card = ScrydexProvider._parse_card(row)
    assert card.image_large == "" and card.image_small == ""

    row = _scrydex_card()
    row.pop("images")
    card = ScrydexProvider._parse_card(row)
    assert card.image_large == "" and card.image_small == ""
    assert ScrydexProvider._parse_card({"name": "no id"}) is None


def test_scrydex_search_sends_auth_headers_and_uses_expansion_query():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/pokemon/v1/expansions":
            return httpx.Response(
                200,
                json={"data": [{"id": "zsv10pt5", "code": "PRE", "name": "Prismatic Evolutions"}], "totalCount": 1},
            )
        if request.url.path == "/pokemon/v1/cards":
            q = parse_qs(request.url.query.decode())["q"][0]
            if "expansion.id:zsv10pt5" in q and "number:71" in q:
                return httpx.Response(
                    200,
                    json={"data": [_scrydex_card("sv8pt5-71", "Dreepy", "71", "PRE", "zsv10pt5", "Prismatic Evolutions")]},
                )
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    provider = ScrydexProvider(
        api_key="secret-key",
        team_id="team-42",
        base_url="https://api.scrydex.test",
        client=_client(handler),
        min_interval=0,
        sleep_fn=lambda s: None,
    )
    cards = provider.search(CardQuery(set_code="PRE", number="71"))
    assert len(cards) == 1
    card = cards[0]
    assert (card.name, card.set_code, card.card_number, card.set_name) == (
        "Dreepy", "PRE", "71", "Prismatic Evolutions",
    )
    assert card.image_large == "https://images.scrydex.test/pokemon/sv8-76/large"

    card_requests = [r for r in seen if r.url.path.endswith("/cards")]
    assert card_requests
    assert card_requests[0].headers["X-Api-Key"] == "secret-key"
    assert card_requests[0].headers["X-Team-ID"] == "team-42"
    for req in seen:
        assert "secret-key" not in req.url.path
        assert "secret-key" not in str(req.url)


def test_scrydex_language_scope_is_optional_and_validated():
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/expansions"):
            return httpx.Response(200, json={"data": [{"id": "x", "code": "SSP"}]})
        return httpx.Response(200, json={"data": [_scrydex_card()]})

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test", language="ja",
        client=_client(handler), min_interval=0,
    )
    provider.search(CardQuery(set_code="SSP", number="76"))
    assert paths[0] == "/pokemon/v1/ja/expansions"
    assert paths[-1] == "/pokemon/v1/ja/cards"

    # Path-injection attempts are ignored and fall back to the unscoped path.
    bad = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test", language="../evil",
        client=_client(lambda r: httpx.Response(200, json={"data": []})), min_interval=0,
    )
    assert bad.language == ""
    assert bad._prefix == "https://api.scrydex.test/pokemon/v1"


def test_scrydex_drops_results_that_do_not_match_code_and_number_locally():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/expansions"):
            return httpx.Response(200, json={"data": [{"id": "sv8", "code": "SSP"}]})
        return httpx.Response(
            200,
            json={
                "data": [
                    _scrydex_card("sv8-76", "Latias ex", "76", "SSP", "sv8"),
                    _scrydex_card("sv8-75", "Latios", "75", "SSP", "sv8"),
                    _scrydex_card("sv8-76-xx", "Wrong Set", "076", "ZZZ", "zzz"),
                ]
            },
        )

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(handler), min_interval=0,
    )
    cards = provider.search(CardQuery(set_code="SSP", number="76"))
    assert [c.card_id for c in cards] == ["sv8-76"]


def test_scrydex_retries_query_after_http_400():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/expansions"):
            return httpx.Response(200, json={"data": [{"id": "sv8", "code": "SSP"}]})
        q = parse_qs(request.url.query.decode())["q"][0]
        calls.append(q)
        if q.startswith("expansion.id"):
            return httpx.Response(400, json={"error": "bad field"})
        if q.startswith('name:"Latias ex" number:76'):
            return httpx.Response(200, json={"data": [_scrydex_card()]})
        return httpx.Response(200, json={"data": []})

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(handler), min_interval=0, sleep_fn=lambda s: None,
    )
    cards = provider.search(CardQuery(name="Latias ex", set_code="SSP", number="76"))
    assert [c.card_id for c in cards] == ["sv8-76"]
    assert calls[0].startswith("expansion.id")
    assert calls[1].startswith('name:"Latias ex"')


def test_scrydex_auth_failure_is_not_retried():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(403, json={"error": "forbidden"})

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(handler), min_interval=0, max_retries=2, sleep_fn=lambda s: None,
    )
    with pytest.raises(ProviderAuthError):
        provider.search(CardQuery(name="Latias ex"))
    assert calls["n"] == 1


def test_scrydex_retries_5xx_and_times_out_after_max_retries():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503)

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(handler), min_interval=0, max_retries=2, sleep_fn=lambda s: None,
    )
    with pytest.raises(ProviderUnavailableError):
        provider.search(CardQuery(name="Latias ex"))
    assert calls["n"] == 3


def test_scrydex_rate_limit_retries_with_retry_after_then_succeeds():
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"data": [_scrydex_card()]})

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(handler), min_interval=0, max_retries=2, sleep_fn=sleeps.append,
    )
    cards = provider.search(CardQuery(name="Latias ex"))
    assert len(cards) == 1
    assert calls["n"] == 2
    assert sleeps and sleeps[0] >= 1.0


def test_scrydex_rate_limit_exhausted_raises():
    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(lambda r: httpx.Response(429, headers={"Retry-After": "0"})),
        min_interval=0, max_retries=1, sleep_fn=lambda s: None,
    )
    with pytest.raises(ProviderRateLimitError):
        provider.search(CardQuery(name="Latias ex"))


def test_scrydex_network_timeout_raises_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(handler), min_interval=0, max_retries=1, sleep_fn=lambda s: None,
    )
    with pytest.raises(ProviderUnavailableError):
        provider.search(CardQuery(name="Latias ex"))


def test_scrydex_keeps_multiple_language_candidates():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/expansions"):
            return httpx.Response(200, json={"data": [{"id": "sv8", "code": "SSP"}]})
        return httpx.Response(
            200,
            json={
                "data": [
                    _scrydex_card("sv8-76", "Latias ex", "76", "SSP", "sv8", "Surging Sparks", "English", "EN"),
                    _scrydex_card("sv8-76-ja", "ラティアスex", "76", "SSP", "sv8", "Surging Sparks", "Japanese", "JA"),
                ]
            },
        )

    provider = ScrydexProvider(
        api_key="k", team_id="t", base_url="https://api.scrydex.test",
        client=_client(handler), min_interval=0,
    )
    cards = provider.search(CardQuery(set_code="SSP", number="76"))
    assert {c.language for c in cards} == {"English", "Japanese"}


# ------------------------------------------------------------------ PokemonTCG
def _ptcg_card(card_id="sv8-76", name="Latias ex", number="76", code="SSP", set_id="sv8"):
    return {
        "id": card_id,
        "name": name,
        "supertype": "Pokémon",
        "number": number,
        "images": {
            "small": f"https://images.pokemontcg.test/{card_id}.png",
            "large": f"https://images.pokemontcg.test/{card_id}_hires.png",
        },
        "set": {"id": set_id, "name": "Surging Sparks", "ptcgoCode": code},
    }


def test_pokemontcg_search_and_mapping():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        q = parse_qs(request.url.query.decode())["q"][0]
        assert "set.ptcgoCode:SSP" in q and "number:76" in q
        return httpx.Response(200, json={"data": [_ptcg_card()]})

    provider = PokemonTCGProvider(
        api_key="ptcg-key", base_url="https://api.pokemontcg.test/v2",
        client=_client(handler), min_interval=0,
    )
    cards = provider.search(CardQuery(set_code="SSP", number="76"))
    assert len(cards) == 1
    card = cards[0]
    assert card.source == "pokemontcg"
    assert card.card_id == "sv8-76"
    assert card.set_code == "SSP"
    assert card.set_name == "Surging Sparks"
    assert card.card_number == "76"
    assert card.language == "English" and card.language_code == "EN"
    assert card.image_large == "https://images.pokemontcg.test/sv8-76_hires.png"
    assert card.image_small == "https://images.pokemontcg.test/sv8-76.png"
    assert card.supertype == "Pokémon"
    assert seen[0].headers["X-Api-Key"] == "ptcg-key"


def test_pokemontcg_works_without_api_key_and_never_sends_empty_header():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [_ptcg_card()]})

    provider = PokemonTCGProvider(
        api_key="", base_url="https://api.pokemontcg.test/v2",
        client=_client(handler), min_interval=0,
    )
    assert provider.is_configured() is True
    assert len(provider.search(CardQuery(name="Latias ex"))) == 1
    assert "X-Api-Key" not in seen[0].headers


def test_pokemontcg_query_fallback_after_400():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = parse_qs(request.url.query.decode())["q"][0]
        calls.append(q)
        if q.startswith("set.ptcgoCode"):
            return httpx.Response(400)
        return httpx.Response(200, json={"data": [_ptcg_card()]})

    provider = PokemonTCGProvider(
        base_url="https://api.pokemontcg.test/v2", client=_client(handler), min_interval=0,
        sleep_fn=lambda s: None,
    )
    cards = provider.search(CardQuery(name="Latias ex", set_code="SSP", number="76"))
    assert [c.card_id for c in cards] == ["sv8-76"]
    assert len(calls) == 2


def test_pokemontcg_network_failure_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    provider = PokemonTCGProvider(
        base_url="https://api.pokemontcg.test/v2", client=_client(handler), min_interval=0,
        max_retries=1, sleep_fn=lambda s: None,
    )
    with pytest.raises(ProviderUnavailableError):
        provider.search(CardQuery(name="Latias ex"))


# ------------------------------------------------------------------ LocalProvider
def _seed(db: Database, **overrides) -> Card:
    values = dict(
        card_id="sv8-76", source="scrydex", name="Latias ex", set_id="sv8",
        set_name="Surging Sparks", set_code="SSP", card_number="76",
        language="English", language_code="EN", supertype="Pokémon",
        image_small="https://images.test/small", image_large="https://images.test/large",
        image_local_path="cards/latias.jpg",
    )
    values.update(overrides)
    with db.session() as session:
        card = Card(**values)
        session.add(card)
        session.flush()
        return card


def test_local_provider_search_by_code_and_number(database: Database):
    _seed(database)
    _seed(database, card_id="sv8-4", name="Budew", card_number="4")
    _seed(database, card_id="x-1", name="Dreepy", set_code="PRE", set_id="zsv10pt5", card_number="71")
    local = LocalProvider(database)

    hits = local.search(CardQuery(set_code="PRE", number="71"))
    assert [c.name for c in hits] == ["Dreepy"]

    hits = local.search(CardQuery(set_code="SSP", number="076"))
    assert [c.card_id for c in hits] == ["sv8-76"]
    assert local.search(CardQuery(set_code="SSP", number="999")) == []

    hits = local.search(CardQuery(name="latias ex"))
    assert [c.card_id for c in hits] == ["sv8-76"]
    assert [c.card_id for c in local.search(CardQuery(name="Latias"))] == ["sv8-76"]
    assert local.search(CardQuery(name="Completely Different")) == []


def test_local_provider_is_offline_provider(database: Database):
    local = LocalProvider(database)
    assert local.online is False
    assert local.is_configured() is True
    assert local.search(CardQuery(name="anything")) == []


def test_card_data_key_and_best_image():
    data = CardData(card_id="1", name="A", image_small="s", image_large="", source="src")
    assert data.key == "src:1"
    assert data.best_image == "s"
    data.image_large = "l"
    assert data.best_image == "l"
