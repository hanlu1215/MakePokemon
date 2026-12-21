"""Simplified Chinese card provider: CardCorpus catalogue + HD card images.

Why this provider exists
------------------------
Most public English APIs (PokemonTCG.io, Scrydex's default scope) only carry
English cards.  The user-facing app is built for Simplified Chinese (简中)
players, so this provider searches a real Simplified Chinese catalogue and
returns Simplified Chinese card names, set names, collector numbers and card
images.

Data sources
------------
* **CardCorpus** (https://cardcorpus.com, data licensed CC BY 4.0) publishes
  the whole Simplified Chinese card catalogue as open static JSON:
    GET {base_url}/cards/zh-hans.json   (~5 MB, one entry per card)
    GET {base_url}/sets/zh-hans.json    (set names + official set codes)
  No API key is required.  The catalogue is cached in memory and on disk
  (``data/cache/cardcorpus``) so searching stays fast and works offline for a
  while.
* **Card images**:
    - CardCorpus serves AVIF card images at 240/480/960 px:
        https://img.cardcorpus.com/s1/960/{picture_id}.avif
      The image files are as wide as CardCorpus holds them (some older cards
      only exist at 300 px), so they are used as the fallback.
    - PokeInvest (https://www.pokeinvest.io) mirrors high-resolution
      Simplified Chinese card images (typically 730-980 px wide, some up to
      1600 px) at:
        https://pokeinvest-japanese-card-images.nyc3.cdn.digitaloceanspaces.com/mirror/p/{hash}/1600.jpg
      The mapping from (set code, collector number) to image hash is read
      from the public set page ``/set/chinese-{set code}`` and cached.  The HD
      lookup is best-effort: if the site is unavailable or a card/set is not
      listed there, we silently fall back to the CardCorpus image.

Note on TCGdex: its ``zh-cn`` catalogue is tiny, its ``zh-cn`` images are
actually Traditional Chinese scans and only 600×825 px, so it is not used as
the Simplified Chinese source.
"""
from __future__ import annotations

import html as html_lib
import json
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from ..matching_utils import normalize_number
from .base import (
    CardData,
    CardQuery,
    HttpProvider,
    ProviderError,
    ProviderUnavailableError,
)

DEFAULT_CARDCORPUS_BASE_URL = "https://pokemon.cardcorpus.com/v1"
DEFAULT_CARDCORPUS_IMAGE_CDN = "https://img.cardcorpus.com/s1"
DEFAULT_POKEINVEST_BASE_URL = "https://www.pokeinvest.io"
DEFAULT_POKEINVEST_IMAGE_BASE_URL = (
    "https://pokeinvest-japanese-card-images.nyc3.cdn.digitaloceanspaces.com/mirror/p"
)

# Set types ordered so regular expansions come before decks / boxes / promos
# when every result matches the search text equally well.
_SET_TYPE_PRIORITY = {
    "expansion": 0,
    "special_expansion": 1,
    "promo": 2,
    "box": 3,
    "deck": 4,
    "prize": 5,
    "energy": 6,
}

_CARD_TYPE_NAMES = {
    "pokemon": "Pokémon",
    "trainer": "Trainer",
    "energy": "Energy",
}

# ----------------------------------------------------------------- HTML parsing (PokeInvest)
_TABLE_ROW_RE = re.compile(r"<tr[\s\S]*?</tr>", re.IGNORECASE)
_CARD_LINK_RE = re.compile(r'href="/card/([^/"]+)/([^"]+)"')
_MIRROR_RE = re.compile(r"/mirror/p/([0-9a-z]+)/240\.jpg", re.IGNORECASE)
_NUMBER_TD_RE = re.compile(
    r'<td[^>]*text-gray-500[^>]*>\s*([^<]+?)\s*</td>', re.IGNORECASE
)
_ATTR_TEXT_RE = re.compile(r'(?:alt|title)="([^"]*)"', re.IGNORECASE)
_ANCHOR_RE = re.compile(
    r'<a\s+href="/card/([^/"]+)/([^"]+)"[^>]*>([\s\S]{0,1500}?)</a>',
    re.IGNORECASE,
)
_HASH_IN_ALT_RE = re.compile(r"#\s*([^\s]+)")
_NUMBER_CANDIDATE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/.\- ]{0,24}$")


def _collector_key(value: Any) -> str:
    """Normalise a collector number for cross-source comparison.

    ``177/204`` → ``177``; ``017/SV-P`` → ``17/SV-P``; ``0403/07`` → ``403``.
    """
    text = str(value or "").strip().upper().replace(" ", "")
    if not text:
        return ""
    if "/" in text:
        first, rest = text.split("/", 1)
        first_norm = normalize_number(first)
        if rest.isdigit():
            return first_norm
        return f"{first_norm}/{normalize_number(rest)}"
    return normalize_number(text)


def _search_key(value: Any) -> str:
    """Loose comparison key: NFKC, case-insensitive, punctuation/space-free."""
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


def _released_rank(card: dict[str, Any]) -> int:
    """Negative YYYYMMDD so newer cards sort first in ascending order."""
    released = card.get("released")
    date = ""
    if isinstance(released, dict):
        date = str(released.get("date") or "")
    elif isinstance(released, str):
        date = released
    digits = re.sub(r"[^0-9]", "", date)[:8]
    return -int(digits) if digits else 0


def _number_rank(card: dict[str, Any]) -> int:
    number = card.get("number")
    raw = ""
    if isinstance(number, dict):
        raw = str(number.get("short") or number.get("printed") or "")
    else:
        raw = str(number or "")
    match = re.match(r"^0*(\d+)", raw.strip())
    return int(match.group(1)) if match else 10**9


def pokeinvest_slug(set_code: str) -> str | None:
    """Map a CardCorpus zh-hans set code to a PokeInvest Chinese set slug."""
    code = (set_code or "").strip().upper()
    if not code:
        return None
    if code.endswith("-P"):
        return "chinese-promo"
    if code == "151C":
        return "chinese-151-collect"
    if code in ("30THC", "30THDC"):
        return "chinese-30th-celebration"
    gem = re.fullmatch(r"CBB(\d+)C", code)
    if gem:
        number = int(gem.group(1))
        return "chinese-gem-pack" if number == 1 else f"chinese-gem-pack-{number}"
    return "chinese-" + re.sub(r"[^a-z0-9]+", "", code.lower())


def _number_from_alt(alt: str) -> str:
    text = html_lib.unescape(alt or "")
    match = _HASH_IN_ALT_RE.search(text)
    if not match:
        return ""
    value = match.group(1).strip()
    if not _NUMBER_CANDIDATE_RE.match(value):
        return ""
    return value


def _clean_number_candidate(value: str) -> str:
    text = html_lib.unescape(value or "").strip()
    if not text or "&" in text or "<" in text:
        return ""
    if not _NUMBER_CANDIDATE_RE.match(text):
        return ""
    return text


def _variant_priority(slug_part: str) -> int:
    """Prefer the plain print over special reverse/ball-pattern variants."""
    lowered = slug_part.lower()
    if any(tag in lowered for tag in ("poke-ball", "master-ball", "reverse", "holo")):
        return 2
    if lowered.endswith("-na"):
        return 0
    return 1


def parse_pokeinvest_set_page(html_text: str, slug: str) -> dict[str, str]:
    """Extract ``{collector key: image hash}`` from a PokeInvest set page."""
    best: dict[str, tuple[int, str]] = {}

    def add(number: str, image_hash: str, link_slug: str, priority: int) -> None:
        if not number or not image_hash:
            return
        key = _collector_key(number)
        if not key:
            return
        current = best.get(key)
        if current is None or priority < current[0]:
            best[key] = (priority, image_hash)

    # 1) Desktop table rows: <tr> ... <a href="/card/slug/..."><img ...hash...>
    for row in _TABLE_ROW_RE.findall(html_text):
        link = _CARD_LINK_RE.search(row)
        mirror = _MIRROR_RE.search(row)
        if not link or not mirror or link.group(1) != slug:
            continue
        number = ""
        td = _NUMBER_TD_RE.search(row)
        if td:
            number = _clean_number_candidate(td.group(1))
        if not number:
            for attr in _ATTR_TEXT_RE.findall(row):
                number = _number_from_alt(attr)
                if number:
                    break
        add(number, mirror.group(1), link.group(2), _variant_priority(link.group(2)))

    # 2) Card grids (top cards / image overview): <a href="/card/slug/..."> ... img ...
    for match in _ANCHOR_RE.finditer(html_text):
        if match.group(1) != slug:
            continue
        inner = match.group(3)
        mirror = _MIRROR_RE.search(inner)
        if not mirror:
            continue
        number = ""
        for attr in _ATTR_TEXT_RE.findall(inner):
            number = _number_from_alt(attr)
            if number:
                break
        link_slug = match.group(2)
        add(number, mirror.group(1), link_slug, _variant_priority(link_slug))

    return {key: image_hash for key, (_, image_hash) in best.items()}


def _atomic_write_json(path: Path, payload: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.part")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()  # type: ignore[possibly-undefined]
        except Exception:
            pass


def _read_json_file(path: Path) -> Any | None:
    try:
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class CardCorpusProvider(HttpProvider):
    name = "cardcorpus"
    label = "简中卡库 CardCorpus"
    online = True

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_CARDCORPUS_BASE_URL,
        image_cdn: str = DEFAULT_CARDCORPUS_IMAGE_CDN,
        catalog: str = "zh-hans",
        cache_dir: Path | None = None,
        hd_images: bool = True,
        pokeinvest_base_url: str = DEFAULT_POKEINVEST_BASE_URL,
        pokeinvest_image_base_url: str = DEFAULT_POKEINVEST_IMAGE_BASE_URL,
        catalog_ttl: float = 7 * 24 * 3600,
        pokeinvest_ttl: float = 24 * 3600,
        client=None,
        timeout: float = 30.0,
        max_retries: int = 2,
        min_interval: float = 0.4,
        sleep_fn: Callable[[float], None] | None = None,
        clock: Callable[[], float] = time.time,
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
        self.base_url = base_url.rstrip("/")
        self.image_cdn = image_cdn.rstrip("/")
        self.catalog = catalog.strip() or "zh-hans"
        self._cache_dir = Path(cache_dir) if cache_dir else None
        self.hd_images = bool(hd_images)
        self.pokeinvest_base_url = pokeinvest_base_url.rstrip("/")
        self.pokeinvest_image_base_url = pokeinvest_image_base_url.rstrip("/")
        self.catalog_ttl = max(0.0, float(catalog_ttl))
        self.pokeinvest_ttl = max(0.0, float(pokeinvest_ttl))
        self._clock = clock

        self._catalog_lock = threading.Lock()
        self._entries: list[tuple[dict[str, Any], dict[str, Any], str, str]] | None = None
        self._catalog_loaded_at = 0.0

        self._pokeinvest_lock = threading.Lock()
        self._pokeinvest_maps: dict[str, tuple[float, dict[str, str]]] = {}
        self._pokeinvest_down_until = 0.0
        self._pokeinvest_cooldown = 120.0

    def is_configured(self) -> bool:
        return True

    # ---------------------------------------------------------------- cache paths
    def _catalog_dir(self) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / "cardcorpus"

    def _pokeinvest_dir(self) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / "pokeinvest"

    def _read_disk_catalog(self, max_age: float | None) -> tuple[list, list] | None:
        directory = self._catalog_dir()
        if directory is None:
            return None
        cards_path = directory / f"{self.catalog}.cards.json"
        sets_path = directory / f"{self.catalog}.sets.json"
        if max_age is not None:
            try:
                now = time.time()
                for path in (cards_path, sets_path):
                    if not path.is_file() or (now - path.stat().st_mtime) > max_age:
                        return None
            except OSError:
                return None
        cards = _read_json_file(cards_path)
        sets = _read_json_file(sets_path)
        if not isinstance(cards, dict) or not isinstance(sets, dict):
            return None
        card_list = cards.get("cards")
        set_list = sets.get("sets")
        if not isinstance(card_list, list) or not isinstance(set_list, list):
            return None
        return card_list, set_list

    def _write_disk_catalog(self, cards_payload: Any, sets_payload: Any) -> None:
        directory = self._catalog_dir()
        if directory is None:
            return
        _atomic_write_json(directory / f"{self.catalog}.cards.json", cards_payload)
        _atomic_write_json(directory / f"{self.catalog}.sets.json", sets_payload)

    # ---------------------------------------------------------------- catalogue
    def _build_entries(
        self, cards_list: list, sets_list: list
    ) -> list[tuple[dict[str, Any], dict[str, Any], str, str]]:
        sets_by_id: dict[str, dict[str, Any]] = {}
        for item in sets_list:
            if isinstance(item, dict) and item.get("id"):
                sets_by_id[str(item["id"])] = item
        entries: list[tuple[dict[str, Any], dict[str, Any], str, str]] = []
        for card in cards_list:
            if not isinstance(card, dict):
                continue
            set_id = str(card.get("set") or "")
            set_info = sets_by_id.get(set_id) or {"id": set_id}
            entries.append(
                (
                    card,
                    set_info,
                    _search_key(card.get("name")),
                    _search_key(card.get("englishName")),
                )
            )
        return entries

    def _load_catalog(self) -> list[tuple[dict[str, Any], dict[str, Any], str, str]]:
        with self._catalog_lock:
            now = self._clock()
            if (
                self._entries is not None
                and self.catalog_ttl > 0
                and (now - self._catalog_loaded_at) < self.catalog_ttl
            ):
                return self._entries

            cached = self._read_disk_catalog(max(0.0, self.catalog_ttl))
            if cached is not None:
                self._entries = self._build_entries(cached[0], cached[1])
                self._catalog_loaded_at = now
                return self._entries

            try:
                cards_payload = self.get_json(
                    f"{self.base_url}/cards/{self.catalog}.json", timeout=self.timeout
                )
                sets_payload = self.get_json(
                    f"{self.base_url}/sets/{self.catalog}.json", timeout=self.timeout
                )
                cards_list = (
                    cards_payload.get("cards") if isinstance(cards_payload, dict) else None
                )
                sets_list = sets_payload.get("sets") if isinstance(sets_payload, dict) else None
                if not isinstance(cards_list, list) or not isinstance(sets_list, list):
                    raise ProviderUnavailableError("简中卡库返回了无法解析的数据。")
                self._write_disk_catalog(cards_payload, sets_payload)
                self._entries = self._build_entries(cards_list, sets_list)
                self._catalog_loaded_at = now
                return self._entries
            except ProviderError:
                # Network failed: use a stale on-disk copy if we have one.
                stale = self._read_disk_catalog(None)
                if stale is not None:
                    self._entries = self._build_entries(stale[0], stale[1])
                    # Retry the network in about five minutes.
                    self._catalog_loaded_at = now - max(0.0, self.catalog_ttl - 300.0)
                    return self._entries
                raise

    # ---------------------------------------------------------------- PokeInvest HD
    def _read_disk_pokeinvest(self, slug: str, max_age: float | None) -> tuple[bool, dict[str, str]]:
        directory = self._pokeinvest_dir()
        if directory is None:
            return False, {}
        path = directory / f"{slug}.json"
        if max_age is not None:
            try:
                if not path.is_file() or (time.time() - path.stat().st_mtime) > max_age:
                    return False, {}
            except OSError:
                return False, {}
        payload = _read_json_file(path)
        if not isinstance(payload, dict) or not isinstance(payload.get("map"), dict):
            return False, {}
        mapping = {str(k): str(v) for k, v in payload["map"].items()}
        return True, mapping

    def _write_disk_pokeinvest(self, slug: str, mapping: dict[str, str]) -> None:
        directory = self._pokeinvest_dir()
        if directory is None:
            return
        _atomic_write_json(directory / f"{slug}.json", {"map": mapping})

    def _pokeinvest_map(self, slug: str) -> dict[str, str]:
        now = self._clock()
        with self._pokeinvest_lock:
            cached = self._pokeinvest_maps.get(slug)
            if cached is not None and (now - cached[0]) < self.pokeinvest_ttl:
                return cached[1]

        fresh, disk_map = self._read_disk_pokeinvest(slug, self.pokeinvest_ttl)
        if fresh:
            with self._pokeinvest_lock:
                self._pokeinvest_maps[slug] = (now, disk_map)
            return disk_map
        _, stale_map = self._read_disk_pokeinvest(slug, None)

        if time.monotonic() < self._pokeinvest_down_until:
            return stale_map

        try:
            page = self.get_text(
                f"{self.pokeinvest_base_url}/set/{slug}",
                timeout=min(self.timeout, 8.0),
            )
        except ProviderError:
            # Do not slow every search down while PokeInvest is unreachable.
            self._pokeinvest_down_until = time.monotonic() + self._pokeinvest_cooldown
            return stale_map
        if page is None:
            mapping: dict[str, str] = {}
        else:
            mapping = parse_pokeinvest_set_page(page, slug)
            if not mapping and f"/card/{slug}/" not in page:
                # A 200 page without any card links is usually a Cloudflare
                # challenge / error page; don't cache it as an empty set.
                self._pokeinvest_down_until = time.monotonic() + self._pokeinvest_cooldown
                return stale_map
        self._write_disk_pokeinvest(slug, mapping)
        with self._pokeinvest_lock:
            self._pokeinvest_maps[slug] = (now, mapping)
        return mapping

    def _resolve_hd_hashes(self, selected: list[tuple[int, dict, dict]]) -> dict[int, str]:
        if not self.hd_images or not selected:
            return {}
        # Only enrich the results the UI will actually show/download; broad
        # searches can match cards from dozens of sets.
        selected = selected[:24]
        card_slugs: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for index, (_score, card, set_info) in enumerate(selected):
            slug = pokeinvest_slug(str(set_info.get("code") or ""))
            if not slug:
                continue
            card_slugs.setdefault(slug, []).append((index, card))
        if not card_slugs:
            return {}

        maps: dict[str, dict[str, str]] = {}
        if len(card_slugs) == 1:
            slug = next(iter(card_slugs))
            maps[slug] = self._pokeinvest_map(slug)
        else:
            # Set pages are independent; fetch a few in parallel (the HTTP
            # client is shared and thread-safe).
            with ThreadPoolExecutor(max_workers=min(4, len(card_slugs))) as pool:
                futures = {
                    pool.submit(self._pokeinvest_map, slug): slug for slug in card_slugs
                }
                for future in as_completed(futures):
                    slug = futures[future]
                    try:
                        maps[slug] = future.result()
                    except Exception:  # pragma: no cover - defensive
                        maps[slug] = {}

        result: dict[int, str] = {}
        for slug, items in card_slugs.items():
            mapping = maps.get(slug) or {}
            if not mapping:
                continue
            for index, card in items:
                image_hash = mapping.get(_collector_key(_printed_number(card)))
                if image_hash:
                    result[index] = image_hash
        return result

    # ------------------------------------------------------------------ mapping
    def _to_card_data(
        self, card: dict[str, Any], set_info: dict[str, Any], hd_hash: str | None = None
    ) -> CardData:
        set_id = str(card.get("set") or set_info.get("id") or "")
        local_id = str(card.get("id") or "")
        picture = card.get("picture") if isinstance(card.get("picture"), dict) else {}
        front = picture.get("front") if isinstance(picture.get("front"), dict) else {}
        picture_id = str(front.get("image") or "").strip()
        corpus_960 = f"{self.image_cdn}/960/{picture_id}.avif" if picture_id else ""
        corpus_480 = f"{self.image_cdn}/480/{picture_id}.avif" if picture_id else ""

        image_large = corpus_960
        image_small = corpus_480 or corpus_960
        fallbacks: list[str] = []
        if hd_hash:
            hd_url = f"{self.pokeinvest_image_base_url}/{hd_hash}/1600.jpg"
            image_large = hd_url
            image_small = corpus_480 or hd_url
            fallbacks = [url for url in (corpus_960, corpus_480) if url]
        elif corpus_480 and corpus_480 != image_large:
            fallbacks = [corpus_480]

        card_type = str(card.get("cardType") or "").strip().lower()
        return CardData(
            card_id=f"{set_id}/{local_id}" if local_id else set_id,
            name=str(card.get("name") or "").strip(),
            set_id=set_id,
            set_name=str(set_info.get("name") or "").strip(),
            set_code=str(set_info.get("code") or set_info.get("printedCode") or "").strip(),
            card_number=_printed_number(card),
            language="简体中文",
            language_code="zh-CN",
            image_small=image_small,
            image_large=image_large,
            supertype=_CARD_TYPE_NAMES.get(card_type, str(card.get("cardType") or "").strip()),
            source=self.name,
            raw=dict(card),
            image_fallbacks=fallbacks,
        )

    # ------------------------------------------------------------------- search
    def _code_matches(self, set_info: dict[str, Any], query_key: str) -> bool:
        if not query_key:
            return True
        set_id = str(set_info.get("id") or "")
        slug = set_id.split("/", 1)[-1] if "/" in set_id else set_id
        candidates = (
            set_info.get("code"),
            set_info.get("printedCode"),
            set_info.get("name"),
            set_info.get("englishName"),
            slug,
        )
        return any(_search_key(value) == query_key for value in candidates if value)

    @staticmethod
    def _name_score(name_key: str, en_key: str, query_key: str) -> int:
        if name_key == query_key:
            return 100
        if en_key == query_key:
            return 95
        if name_key.startswith(query_key):
            return 85
        if en_key.startswith(query_key):
            return 75
        if query_key in name_key:
            return 65
        if query_key in en_key:
            return 55
        return 0

    def search(self, query: CardQuery) -> list[CardData]:
        entries = self._load_catalog()
        name_key = _search_key(query.name)
        code_key = _search_key(query.set_code)
        set_name_key = _search_key(query.set_name)
        number_key = _collector_key(query.number) if query.number else ""

        matched: list[tuple[int, dict[str, Any], dict[str, Any]]] = []
        for card, set_info, card_name_key, card_en_key in entries:
            if code_key and not self._code_matches(set_info, code_key):
                continue
            if number_key and _collector_key(_printed_number(card)) != number_key:
                continue
            if set_name_key:
                set_names = (
                    _search_key(set_info.get("name")),
                    _search_key(set_info.get("englishName")),
                )
                if not any(set_name_key in value for value in set_names if value):
                    continue
            if name_key:
                score = self._name_score(card_name_key, card_en_key, name_key)
                if score <= 0:
                    continue
            else:
                score = 1
            matched.append((score, card, set_info))

        def sort_key(item: tuple[int, dict[str, Any], dict[str, Any]]):
            score, card, set_info = item
            set_type = str(set_info.get("type") or "").strip().lower()
            return (
                -score,
                _SET_TYPE_PRIORITY.get(set_type, 7),
                _released_rank(card),
                str(set_info.get("id") or ""),
                _number_rank(card),
                str(card.get("id") or ""),
            )

        matched.sort(key=sort_key)
        limit = max(1, int(query.limit or 30)) * 2
        selected = matched[:limit]
        hd_hashes = self._resolve_hd_hashes(selected)
        cards: list[CardData] = []
        seen: set[str] = set()
        for index, (_score, card, set_info) in enumerate(selected):
            data = self._to_card_data(card, set_info, hd_hashes.get(index))
            if not data.card_id or not data.name or data.card_id in seen:
                continue
            seen.add(data.card_id)
            cards.append(data)
        return cards


def _printed_number(card: dict[str, Any]) -> str:
    number = card.get("number")
    if isinstance(number, dict):
        printed = number.get("printed") or number.get("short")
        if printed:
            return str(printed).strip()
    elif number:
        return str(number).strip()
    return str(card.get("id") or "").strip()


__all__ = [
    "CardCorpusProvider",
    "parse_pokeinvest_set_page",
    "pokeinvest_slug",
    "DEFAULT_CARDCORPUS_BASE_URL",
    "DEFAULT_POKEINVEST_BASE_URL",
    "DEFAULT_POKEINVEST_IMAGE_BASE_URL",
]
