"""Scrydex Pokémon card provider (primary online source).

Docs: https://scrydex.com/docs/pokemon/cards
  GET https://api.scrydex.com/pokemon/v1/cards?q=...&page=1&page_size=100
  Headers: X-Api-Key, X-Team-ID

Notes
-----
* Language coverage is whatever the API actually returns.  The language scope
  (``SCRYDEX_LANGUAGE``) is optional; when empty the unscoped endpoint is used
  and every returned language is kept as a candidate.
* Image URLs are always taken verbatim from the API response.  We never build
  or guess an image URL from a card id.
* Lucene query support can differ between plans / endpoints, so every search
  is a sequence of increasingly broad queries.  Results are re-checked locally.
"""
from __future__ import annotations

import re
import threading
from typing import Any, Callable

import httpx

from ..matching_utils import codes_match, normalize_number
from .base import (
    CardData,
    CardQuery,
    HttpProvider,
    ProviderAuthError,
    ProviderError,
    ProviderQueryError,
)

_LANG_SCOPE_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z]{2,4})?$")


def _escape_lucene(value: str) -> str:
    cleaned = "".join(ch for ch in str(value) if ch >= " ").strip()
    return cleaned.replace("\\", "\\\\").replace('"', '\\"')


def _term(value: str) -> str:
    cleaned = "".join(ch for ch in str(value) if ch >= " ").strip()
    if re.fullmatch(r"[A-Za-z0-9_.-]+", cleaned):
        return cleaned
    return f'"{_escape_lucene(cleaned)}"'


class ScrydexProvider(HttpProvider):
    name = "scrydex"
    label = "Scrydex"
    online = True

    def __init__(
        self,
        *,
        api_key: str = "",
        team_id: str = "",
        base_url: str = "https://api.scrydex.com",
        language: str = "",
        client: httpx.Client | None = None,
        timeout: float = 15.0,
        max_retries: int = 2,
        min_interval: float = 0.25,
        sleep_fn: Callable[[float], None] | None = None,
        expansion_ttl: float = 3600.0,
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
        self.team_id = (team_id or "").strip()
        self.base_url = base_url.rstrip("/")
        lang = (language or "").strip().lower()
        self.language = lang if _LANG_SCOPE_RE.match(lang) else ""
        self._expansion_lock = threading.Lock()
        self._expansion_map: dict[str, list[str]] | None = None
        self._expansion_ts = 0.0
        self._expansion_ttl = expansion_ttl

    # ------------------------------------------------------------------ config
    def is_configured(self) -> bool:
        return bool(self.api_key and self.team_id)

    @property
    def _prefix(self) -> str:
        if self.language:
            return f"{self.base_url}/pokemon/v1/{self.language}"
        return f"{self.base_url}/pokemon/v1"

    def _headers(self) -> dict[str, str]:
        return {
            "X-Api-Key": self.api_key,
            "X-Team-ID": self.team_id,
            "Accept": "application/json",
        }

    # ------------------------------------------------------------- expansions
    def _get_expansion_map(self) -> dict[str, list[str]]:
        import time as _time

        with self._expansion_lock:
            now = _time.monotonic()
            if self._expansion_map is not None and (now - self._expansion_ts) < self._expansion_ttl:
                return self._expansion_map
            mapping: dict[str, list[str]] = {}
            for page in range(1, 16):
                payload = self.get_json(
                    f"{self._prefix}/expansions",
                    params={"page": page, "page_size": 100},
                    headers=self._headers(),
                )
                if payload is None:
                    break
                rows = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(rows, list) or not rows:
                    break
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    code = str(row.get("code") or "").strip().upper()
                    exp_id = str(row.get("id") or "").strip()
                    if code and exp_id and exp_id not in mapping.setdefault(code, []):
                        mapping[code].append(exp_id)
                total = payload.get("totalCount")
                if len(rows) < 100:
                    break
                if isinstance(total, int) and page * 100 >= total:
                    break
            self._expansion_map = mapping
            self._expansion_ts = now
            return mapping

    def _expansion_ids_for(self, set_code: str) -> list[str]:
        if not set_code:
            return []
        try:
            mapping = self._get_expansion_map()
        except ProviderError:
            return []
        return mapping.get(set_code.strip().upper(), [])[:10]

    @staticmethod
    def _expansion_clause(ids: list[str]) -> str:
        if len(ids) == 1:
            return f"expansion.id:{_term(ids[0])}"
        return "(" + " OR ".join(f"expansion.id:{_term(i)}" for i in ids) + ")"

    # ------------------------------------------------------------------ search
    def _build_plans(
        self, query: CardQuery
    ) -> list[tuple[str, bool, bool, set[str]]]:
        """Return (q, filter_code, filter_number, expansion_ids) tuples."""
        name = (query.name or "").strip()
        code = (query.set_code or "").strip()
        number = (query.number or "").strip()
        exp_ids = set(self._expansion_ids_for(code)) if code else set()
        plans: list[tuple[str, bool, bool, set[str]]] = []

        if code and number and exp_ids:
            plans.append(
                (
                    f"{self._expansion_clause(sorted(exp_ids))} number:{_term(number)}",
                    True,
                    True,
                    exp_ids,
                )
            )
        if code and number and not exp_ids:
            # Field may not exist on every plan; a 400 is handled by trying the
            # next plan.
            plans.append(
                (f"expansion.code:{_term(code)} number:{_term(number)}", True, True, set())
            )
        if name and number:
            plans.append(
                (f'name:"{_escape_lucene(name)}" number:{_term(number)}', False, True, set())
            )
        if name:
            plans.append((f'!name:"{_escape_lucene(name)}"', False, False, set()))
            plans.append((f'name:"{_escape_lucene(name)}"', False, False, set()))
        if code and exp_ids and not name and not number:
            plans.append((self._expansion_clause(sorted(exp_ids)), True, False, exp_ids))
        # De-duplicate while preserving order.
        seen: set[str] = set()
        unique: list[tuple[str, bool, bool, set[str]]] = []
        for plan in plans:
            if plan[0] not in seen:
                seen.add(plan[0])
                unique.append(plan)
        return unique

    def search(self, query: CardQuery) -> list[CardData]:
        if not self.is_configured():
            raise ProviderAuthError("Scrydex 未配置（缺少 SCRYDEX_API_KEY 或 SCRYDEX_TEAM_ID）。")

        plans = self._build_plans(query)
        if not plans:
            return []

        page_size = max(10, min(100, query.limit * 2))
        last_query_error: ProviderQueryError | None = None
        succeeded = False

        for q, filter_code, filter_number, exp_ids in plans:
            try:
                payload = self.get_json(
                    f"{self._prefix}/cards",
                    params={"q": q, "page": 1, "page_size": page_size},
                    headers=self._headers(),
                )
            except ProviderQueryError as exc:
                last_query_error = exc
                continue
            succeeded = True
            rows = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                rows = []
            cards: list[CardData] = []
            seen: set[str] = set()
            wanted_code = (query.set_code or "").strip().upper()
            wanted_number = normalize_number(query.number)
            for row in rows:
                card = self._parse_card(row)
                if card is None or card.card_id in seen:
                    continue
                if filter_code and wanted_code:
                    by_code = codes_match(card.set_code, wanted_code)
                    by_id = card.set_id in exp_ids
                    if not (by_code or by_id):
                        continue
                if filter_number and wanted_number:
                    if normalize_number(card.card_number) != wanted_number:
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

    # ----------------------------------------------------------------- mapping
    @staticmethod
    def _parse_card(row: Any) -> CardData | None:
        if not isinstance(row, dict):
            return None
        card_id = str(row.get("id") or "").strip()
        name = str(row.get("name") or "").strip()
        if not card_id or not name:
            return None

        images = row.get("images")
        front: dict[str, Any] = {}
        if isinstance(images, list):
            for item in images:
                if isinstance(item, dict) and str(item.get("type") or "").lower() == "front":
                    front = item
                    break
            if not front:
                front = next((i for i in images if isinstance(i, dict)), {})

        large = str(front.get("large") or front.get("medium") or front.get("small") or "").strip()
        small = str(front.get("small") or front.get("medium") or large).strip()
        if large and not large.lower().startswith(("http://", "https://")):
            large = ""
        if small and not small.lower().startswith(("http://", "https://")):
            small = ""
        large = large or small
        small = small or large

        expansion = row.get("expansion") if isinstance(row.get("expansion"), dict) else {}
        return CardData(
            card_id=card_id,
            name=name,
            set_id=str(expansion.get("id") or "").strip(),
            set_name=str(expansion.get("name") or "").strip(),
            set_code=str(expansion.get("code") or "").strip(),
            card_number=str(row.get("number") or "").strip(),
            language=str(row.get("language") or expansion.get("language") or "").strip(),
            language_code=str(
                row.get("language_code") or expansion.get("language_code") or ""
            ).strip(),
            image_small=small,
            image_large=large,
            supertype=str(row.get("supertype") or "").strip(),
            source="scrydex",
            raw=row,
        )
