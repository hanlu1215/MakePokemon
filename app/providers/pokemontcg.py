"""PokemonTCG API provider (compatibility data source only).

Docs: https://docs.pokemontcg.io/api-reference/cards/search-cards
  GET https://api.pokemontcg.io/v2/cards?q=name:"Latias ex"&pageSize=30
  Optional header: X-Api-Key

The public API is in a deprecation phase and is only used as a fallback when
Scrydex is not configured or fails.  Data is English-only.
"""
from __future__ import annotations

import re
from typing import Any, Callable

import httpx

from ..matching_utils import normalize_number
from .base import CardData, CardQuery, HttpProvider, ProviderQueryError


def _escape(value: str) -> str:
    cleaned = "".join(ch for ch in str(value) if ch >= " ").strip()
    return cleaned.replace("\\", "\\\\").replace('"', '\\"')


def _term(value: str) -> str:
    cleaned = "".join(ch for ch in str(value) if ch >= " ").strip()
    if re.fullmatch(r"[A-Za-z0-9_.-]+", cleaned):
        return cleaned
    return f'"{_escape(cleaned)}"'


class PokemonTCGProvider(HttpProvider):
    name = "pokemontcg"
    label = "PokemonTCG API"
    online = True

    def __init__(
        self,
        *,
        api_key: str = "",
        base_url: str = "https://api.pokemontcg.io/v2",
        client: httpx.Client | None = None,
        timeout: float = 15.0,
        max_retries: int = 2,
        min_interval: float = 0.25,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        kwargs: dict[str, Any] = dict(
            client=client,
            timeout=timeout,
            max_retries=max_retries,
            min_interval=min_interval,
        )
        if sleep_fn is not None:
            kwargs["sleep_fn"] = sleep_fn
        super().__init__(**kwargs)
        self.api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")

    def is_configured(self) -> bool:
        # The v2 API works without a key (with lower rate limits).
        return True

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        return headers

    def _build_queries(self, query: CardQuery) -> list[tuple[str, bool, bool]]:
        """Return (q, filter_code, filter_number)."""
        name = (query.name or "").strip()
        code = (query.set_code or "").strip()
        number = (query.number or "").strip()
        plans: list[tuple[str, bool, bool]] = []
        if code and number:
            safe_code = code if re.fullmatch(r"[A-Za-z0-9_.-]+", code) else f'"{_escape(code)}"'
            plans.append((f"set.ptcgoCode:{safe_code} number:{_term(number)}", True, True))
            plans.append(
                (f'name:"{_escape(name)}" number:{_term(number)}' if name else f"number:{_term(number)}", False, True)
            )
        elif name and number:
            plans.append((f'name:"{_escape(name)}" number:{_term(number)}', False, True))
        if name:
            plans.append((f'name:"{_escape(name)}"', False, False))
        seen: set[str] = set()
        result: list[tuple[str, bool, bool]] = []
        for plan in plans:
            if plan[0] not in seen:
                seen.add(plan[0])
                result.append(plan)
        return result

    def search(self, query: CardQuery) -> list[CardData]:
        plans = self._build_queries(query)
        if not plans:
            return []
        page_size = max(10, min(250, query.limit * 2))
        last_query_error: ProviderQueryError | None = None
        succeeded = False
        for q, filter_code, filter_number in plans:
            try:
                payload = self.get_json(
                    f"{self.base_url}/cards",
                    params={"q": q, "page": 1, "pageSize": page_size},
                    headers=self._headers(),
                )
            except ProviderQueryError as exc:
                # The query syntax was rejected: try a simpler plan.
                last_query_error = exc
                continue
            succeeded = True
            if payload is None:
                continue
            rows = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                continue
            cards: list[CardData] = []
            seen: set[str] = set()
            for row in rows:
                card = self._parse_card(row)
                if card is None or card.card_id in seen:
                    continue
                if filter_code and (query.set_code or "").strip():
                    if card.set_code.upper() != query.set_code.strip().upper():
                        continue
                if filter_number and normalize_number(query.number):
                    if normalize_number(card.card_number) != normalize_number(query.number):
                        continue
                seen.add(card.card_id)
                cards.append(card)
                if len(cards) >= max(query.limit, 1) * 2:
                    break
            if cards:
                return cards[: max(query.limit, 1) * 2]
        if not succeeded and last_query_error is not None:
            raise last_query_error
        return []

    @staticmethod
    def _parse_card(row: Any) -> CardData | None:
        if not isinstance(row, dict):
            return None
        card_id = str(row.get("id") or "").strip()
        name = str(row.get("name") or "").strip()
        if not card_id or not name:
            return None
        images = row.get("images") if isinstance(row.get("images"), dict) else {}
        large = str(images.get("large") or images.get("small") or "").strip()
        small = str(images.get("small") or large).strip()
        for key, value in (("large", large), ("small", small)):
            if value and not value.lower().startswith(("http://", "https://")):
                if key == "large":
                    large = ""
                else:
                    small = ""
        large = large or small
        small = small or large
        set_info = row.get("set") if isinstance(row.get("set"), dict) else {}
        set_code = str(set_info.get("ptcgoCode") or "").strip()
        return CardData(
            card_id=card_id,
            name=name,
            set_id=str(set_info.get("id") or "").strip(),
            set_name=str(set_info.get("name") or "").strip(),
            set_code=set_code,
            card_number=str(row.get("number") or "").strip(),
            language="English",
            language_code="EN",
            image_small=small,
            image_large=large,
            supertype=str(row.get("supertype") or "").strip(),
            source="pokemontcg",
            raw=row,
        )
