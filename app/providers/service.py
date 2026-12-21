"""CardService: orchestrates providers, SQLite caching and image downloads."""
from __future__ import annotations

import hashlib
import io
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx
from PIL import Image
from sqlalchemy import select

from ..config import Settings
from ..db import Card, Database, utcnow
from ..image_utils import (
    ImageInfo,
    ImageValidationError,
    inspect_image_bytes,
    media_url,
    save_sanitized_upload,
)
from .base import (
    CardData,
    CardQuery,
    ImageDownloadError,
    ProviderAuthError,
    ProviderError,
    ProviderQueryError,
    ProviderRateLimitError,
    ProviderUnavailableError,
)
from .cardcorpus import CardCorpusProvider
from .local import LocalProvider
from .pokemontcg import PokemonTCGProvider
from .scrydex import ScrydexProvider

MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024


@dataclass
class SearchResult:
    cards: list[Card] = field(default_factory=list)
    source: str = "none"
    cached: bool = False
    errors: list[str] = field(default_factory=list)


def _safe_filename_part(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", value).strip("_")
    return cleaned[:48] or "card"


def card_to_dict(card: Card, settings: Settings) -> dict[str, Any]:
    """Serialize a Card for API responses (candidate lists, matched card)."""
    image_url = media_url(card.image_local_path)
    width = height = None
    if image_url and card.image_local_path:
        path = settings.data_dir / card.image_local_path
        try:
            with Image.open(path) as image:
                width, height = image.size
        except Exception:
            image_url = None
            width = height = None
    return {
        "key": card.key,
        "card_id": card.card_id,
        "name": card.name,
        "set_id": card.set_id,
        "set_name": card.set_name,
        "set_code": card.set_code,
        "card_number": card.card_number,
        "language": card.language,
        "language_code": card.language_code,
        "supertype": card.supertype,
        "source": card.source,
        "image_small": card.image_small,
        "image_large": card.image_large,
        "image_url": image_url,
        "image_width": width,
        "image_height": height,
        "local_image": bool(image_url),
        "last_updated": card.last_updated.isoformat() if card.last_updated else None,
    }


class CardService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        *,
        providers: list | None = None,
        local_provider: LocalProvider | None = None,
        download_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.db = db
        self._sleep = sleep_fn
        self.local = local_provider or LocalProvider(db)
        if providers is None:
            providers = self._build_default_providers(settings, sleep_fn=sleep_fn)
        self.providers: list = []
        for provider in providers:
            if getattr(provider, "online", True) and not settings.enable_online:
                continue
            self.providers.append(provider)
        self.online_providers = [p for p in self.providers if getattr(p, "online", True)]
        self._owns_download_client = download_client is None
        self._download_client = download_client or httpx.Client(
            timeout=settings.http_timeout,
            follow_redirects=True,
            headers={"User-Agent": "PokePrintStudio/1.0"},
        )
        self._locks_guard = threading.Lock()
        self._image_locks: dict[str, threading.Lock] = {}
        # Short per-provider circuit breaker so an offline machine does not
        # retry a dead endpoint for every matching stage of every card.
        self._provider_cooldown: dict[str, float] = {}
        self._cooldown_seconds = 30.0

    # ------------------------------------------------------------------ setup
    @staticmethod
    def _build_default_providers(
        settings: Settings, sleep_fn: Callable[[float], None] = time.sleep
    ) -> list:
        providers: list = []
        if settings.enable_online:
            # Simplified Chinese catalogue first: the app is built for 简中
            # players, so Chinese names/prints should win over English results.
            if settings.cardcorpus_enabled:
                providers.append(
                    CardCorpusProvider(
                        base_url=settings.cardcorpus_base_url,
                        image_cdn=settings.cardcorpus_image_cdn,
                        catalog=settings.cardcorpus_catalog,
                        cache_dir=settings.cache_dir,
                        hd_images=settings.cardcorpus_hd_images,
                        pokeinvest_base_url=settings.pokeinvest_base_url,
                        pokeinvest_image_base_url=settings.pokeinvest_image_base_url,
                        catalog_ttl=settings.cardcorpus_catalog_ttl,
                        timeout=max(settings.http_timeout, 30.0),
                        max_retries=settings.http_max_retries,
                        min_interval=settings.cardcorpus_min_interval,
                        sleep_fn=sleep_fn,
                    )
                )
            if settings.scrydex_api_key and settings.scrydex_team_id:
                providers.append(
                    ScrydexProvider(
                        api_key=settings.scrydex_api_key,
                        team_id=settings.scrydex_team_id,
                        base_url=settings.scrydex_base_url,
                        language=settings.scrydex_language,
                        timeout=settings.http_timeout,
                        max_retries=settings.http_max_retries,
                        min_interval=settings.scrydex_min_interval,
                        sleep_fn=sleep_fn,
                    )
                )
            providers.append(
                PokemonTCGProvider(
                    api_key=settings.pokemontcg_api_key,
                    base_url=settings.pokemontcg_base_url,
                    timeout=settings.http_timeout,
                    max_retries=settings.http_max_retries,
                    min_interval=settings.pokemontcg_min_interval,
                    sleep_fn=sleep_fn,
                )
            )
        return providers

    def provider_status(self) -> dict[str, Any]:
        return {
            "online_enabled": self.settings.enable_online,
            "cardcorpus_configured": bool(
                self.settings.enable_online and self.settings.cardcorpus_enabled
            ),
            "scrydex_configured": bool(
                self.settings.scrydex_api_key and self.settings.scrydex_team_id
            ),
            "pokemontcg_configured": self.settings.enable_online,
            "providers": [
                {
                    "name": p.name,
                    "label": p.label,
                    "configured": p.is_configured(),
                    "online": getattr(p, "online", True),
                }
                for p in self.providers
            ]
            + [{"name": "local", "label": "本地缓存", "configured": True, "online": False}],
            "scrydex_language_scope": self.settings.scrydex_language or "all",
        }

    def close(self) -> None:
        for provider in self.providers:
            try:
                provider.close()
            except Exception:
                pass
        if self._owns_download_client:
            self._download_client.close()

    # ------------------------------------------------------------------ search
    def search(self, query: CardQuery, force_refresh: bool = False) -> SearchResult:
        if not force_refresh:
            local_cards = self._local_search(query)
            cached_hits = [card for card in local_cards if self._has_local_image(card)]
            if cached_hits:
                return SearchResult(cards=cached_hits, source="cache", cached=True)

        errors: list[str] = []
        online_found: list[CardData] = []
        source = ""
        if self.settings.enable_online and self.online_providers:
            now = time.monotonic()
            for provider in self.online_providers:
                if self._provider_cooldown.get(provider.name, 0.0) > now:
                    errors.append(f"{provider.label}：近期请求失败，已暂时跳过。")
                    continue
                try:
                    found = provider.search(query)
                except (ProviderAuthError, ProviderRateLimitError, ProviderUnavailableError) as exc:
                    self._provider_cooldown[provider.name] = (
                        time.monotonic() + self._cooldown_seconds
                    )
                    errors.append(f"{provider.label}：{exc}")
                    continue
                except ProviderError as exc:
                    errors.append(f"{provider.label}：{exc}")
                    continue
                except Exception as exc:  # pragma: no cover - defensive
                    errors.append(f"{provider.label}：未知错误 {exc}")
                    continue
                if found:
                    online_found = found
                    source = provider.name
                    break
        else:
            errors.append("未启用在线数据源，仅使用本地缓存。")

        if online_found:
            models: list[Card] = []
            for item in online_found[:40]:
                try:
                    model = self.upsert_card(item)
                    # Keep fallback image URLs on the in-memory ORM object for
                    # this request (the DB table has no column for them).
                    model._image_fallbacks = list(getattr(item, "image_fallbacks", None) or [])
                    models.append(model)
                except Exception as exc:  # pragma: no cover - defensive
                    errors.append(f"写入本地数据库失败：{exc}")
            self.ensure_images(
                models[: max(1, self.settings.max_candidate_images)], errors=errors
            )
            return SearchResult(cards=models, source=source, cached=False, errors=errors)

        local_cards = self._local_search(query)
        return SearchResult(
            cards=local_cards,
            source="cache" if local_cards else "none",
            cached=bool(local_cards),
            errors=errors,
        )

    def _local_search(self, query: CardQuery) -> list[Card]:
        try:
            return self.local.search(query)
        except Exception:  # pragma: no cover - defensive
            return []

    # --------------------------------------------------------------- card rows
    def upsert_card(self, data: CardData) -> Card:
        if not data.source:
            raise ValueError("CardData.source is required")
        with self.db.session() as session:
            card = session.scalar(
                select(Card).where(Card.source == data.source, Card.card_id == data.card_id)
            )
            if card is None:
                card = Card(card_id=data.card_id, source=data.source)
                session.add(card)
            card.name = data.name or card.name or ""
            card.set_id = data.set_id or card.set_id or ""
            card.set_name = data.set_name or card.set_name or ""
            card.set_code = data.set_code or card.set_code or ""
            card.card_number = data.card_number or card.card_number or ""
            card.language = data.language or card.language or ""
            card.language_code = data.language_code or card.language_code or ""
            card.image_small = data.image_small or card.image_small or ""
            card.image_large = data.image_large or card.image_large or ""
            card.supertype = data.supertype or card.supertype or ""
            card.last_updated = utcnow()
            session.flush()
            if card.image_local_path and not self._has_local_image(card):
                card.image_local_path = None
            return card

    def find_card(self, card_key: str) -> Card | None:
        """Find a card by ``source:card_id`` key."""
        if not card_key or ":" not in card_key:
            return None
        source, card_id = card_key.split(":", 1)
        with self.db.session() as session:
            return session.scalar(
                select(Card).where(Card.source == source, Card.card_id == card_id)
            )

    # ------------------------------------------------------------------ images
    def _has_local_image(self, card: Card) -> bool:
        rel = card.image_local_path
        if not rel:
            return False
        data_root = self.settings.data_dir.resolve()
        try:
            full = (data_root / rel).resolve()
            full.relative_to(data_root)
        except (ValueError, OSError):
            return False
        return full.is_file()

    def _lock_for(self, key: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._image_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._image_locks[key] = lock
            return lock

    def ensure_images(
        self, cards: list[Card], *, errors: list[str] | None = None, max_workers: int = 4
    ) -> None:
        """Download missing images for several cards (in parallel when >1)."""
        targets = [card for card in cards if not self._has_local_image(card)]
        if not targets:
            return

        def download(card: Card) -> str | None:
            try:
                self.ensure_image(card)
            except ImageDownloadError as exc:
                return f"图片下载失败（{card.name or card.card_id}）：{exc}"
            return None

        if len(targets) == 1 or max_workers <= 1:
            messages = [download(card) for card in targets]
        else:
            with ThreadPoolExecutor(max_workers=min(max_workers, len(targets))) as pool:
                messages = list(pool.map(download, targets))
        if errors is not None:
            errors.extend(message for message in messages if message)

    def ensure_image(self, card: Card, force: bool = False) -> str:
        """Download and cache the best image for a card. Returns data-relative path."""
        if not force and self._has_local_image(card):
            return str(card.image_local_path)
        lock = self._lock_for(card.key)
        with lock:
            if not force and self._has_local_image(card):
                return str(card.image_local_path)
            url = (card.image_large or card.image_small or "").strip()
            if not url:
                raise ImageDownloadError("该卡牌没有可用的图片地址。")
            if not url.lower().startswith(("http://", "https://")):
                raise ImageDownloadError("图片地址无效。")
            # Try the primary URL, then the small image and any provider-supplied
            # fallback URLs (e.g. an HD mirror followed by the catalogue image).
            candidates: list[str] = []
            for candidate in (
                url,
                *(getattr(card, "_image_fallbacks", None) or []),
                card.image_small,
            ):
                candidate = (candidate or "").strip()
                if (
                    candidate
                    and candidate not in candidates
                    and candidate.lower().startswith(("http://", "https://"))
                ):
                    candidates.append(candidate)
            raw = b""
            info: ImageInfo | None = None
            errors: list[str] = []
            for candidate in candidates:
                try:
                    downloaded = self._download(candidate)
                    decoded = inspect_image_bytes(
                        downloaded,
                        max_pixels=self.settings.max_image_pixels,
                        max_side=self.settings.max_image_side,
                    )
                except ImageDownloadError as exc:
                    errors.append(str(exc))
                    continue
                except ImageValidationError as exc:
                    errors.append(f"下载的图片无效：{exc}")
                    continue
                raw, info = downloaded, decoded
                break
            if info is None:
                message = "；".join(dict.fromkeys(errors)) or "图片下载失败。"
                raise ImageDownloadError(message)
            assert raw
            rel = self._store_downloaded_image(card, raw, info)
            with self.db.session() as session:
                row = session.scalar(
                    select(Card).where(Card.source == card.source, Card.card_id == card.card_id)
                )
                if row is not None:
                    row.image_local_path = rel
                    row.last_updated = utcnow()
            card.image_local_path = rel
            return rel

    def _store_downloaded_image(self, card: Card, raw: bytes, info: ImageInfo) -> str:
        cards_dir = self.settings.cards_dir
        cards_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(card.key.encode("utf-8")).hexdigest()[:10]
        base = f"{_safe_filename_part(card.source)}_{_safe_filename_part(card.card_id)}_{digest}"
        if info.format in ("JPEG", "PNG"):
            ext = "jpg" if info.format == "JPEG" else "png"
            filename = f"{base}.{ext}"
            target = cards_dir / filename
            payload = raw
        else:
            # Formats ReportLab cannot embed reliably (e.g. CardCorpus AVIF,
            # WEBP) are re-encoded as JPEG: much smaller print PDFs than PNG.
            filename = f"{base}.jpg"
            target = cards_dir / filename
            try:
                with Image.open(io.BytesIO(raw)) as image:
                    has_alpha = image.mode in ("RGBA", "LA") or (
                        image.mode == "P" and "transparency" in image.info
                    )
                    if has_alpha:
                        rgba = image.convert("RGBA")
                        background = Image.new("RGB", rgba.size, (255, 255, 255))
                        background.paste(rgba, mask=rgba.split()[-1])
                        rgb = background
                    else:
                        rgb = image.convert("RGB")
                    out = io.BytesIO()
                    rgb.save(out, "JPEG", quality=95, optimize=True)
                    payload = out.getvalue()
            except Exception as exc:
                raise ImageDownloadError(f"图片格式转换失败：{exc}") from exc
        tmp = cards_dir / f".{filename}.part"
        try:
            tmp.write_bytes(payload)
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return f"cards/{filename}"

    def _download(self, url: str) -> bytes:
        max_retries = max(0, self.settings.http_max_retries)
        last_error: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                with self._download_client.stream(
                    "GET", url, timeout=self.settings.http_timeout
                ) as response:
                    status = response.status_code
                    if status == 200:
                        length = response.headers.get("content-length")
                        if length and length.isdigit() and int(length) > MAX_DOWNLOAD_BYTES:
                            raise ImageDownloadError("图片文件过大，已拒绝下载。")
                        chunks: list[bytes] = []
                        total = 0
                        for chunk in response.iter_bytes(64 * 1024):
                            total += len(chunk)
                            if total > MAX_DOWNLOAD_BYTES:
                                raise ImageDownloadError("图片文件过大，已拒绝下载。")
                            chunks.append(chunk)
                        data = b"".join(chunks)
                        if not data:
                            raise ImageDownloadError("图片服务器返回了空内容。")
                        return data
                    if status in (401, 403):
                        raise ImageDownloadError(f"图片服务器拒绝访问（HTTP {status}）。")
                    if status == 404:
                        raise ImageDownloadError("图片不存在（HTTP 404）。")
                    if status == 429 or status >= 500:
                        last_error = ImageDownloadError(f"图片服务器暂时不可用（HTTP {status}）。")
                        if attempt < max_retries:
                            self._sleep(min(0.5 * (2 ** attempt), 5.0))
                            continue
                        raise last_error
                    raise ImageDownloadError(f"图片下载失败（HTTP {status}）。")
            except ImageDownloadError:
                raise
            except httpx.TimeoutException as exc:
                last_error = ImageDownloadError(f"图片下载超时：{exc}")
                if attempt < max_retries:
                    self._sleep(min(0.5 * (2 ** attempt), 5.0))
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = ImageDownloadError(f"图片下载失败：{exc}")
                if attempt < max_retries:
                    self._sleep(min(0.5 * (2 ** attempt), 5.0))
                    continue
                raise last_error from exc
        raise last_error or ImageDownloadError("图片下载失败。")

    # -------------------------------------------------------------- manual files
    def save_manual_image(self, raw: bytes) -> dict[str, Any]:
        uploaded = save_sanitized_upload(
            raw,
            self.settings.uploads_dir,
            max_pixels=self.settings.max_image_pixels,
            max_side=self.settings.max_image_side,
            prefix="manual_",
        )
        rel = f"uploads/{uploaded.filename}"
        return self._uploaded_payload(rel, uploaded.width, uploaded.height)

    def save_back_image(self, raw: bytes) -> dict[str, Any]:
        uploaded = save_sanitized_upload(
            raw,
            self.settings.back_dir,
            max_pixels=self.settings.max_image_pixels,
            max_side=self.settings.max_image_side,
            prefix="back_",
        )
        rel = f"back/{uploaded.filename}"
        return self._uploaded_payload(rel, uploaded.width, uploaded.height)

    @staticmethod
    def _uploaded_payload(rel: str, width: int, height: int) -> dict[str, Any]:
        return {
            "path": rel,
            "url": media_url(rel),
            "width": width,
            "height": height,
        }


__all__ = [
    "CardService",
    "SearchResult",
    "card_to_dict",
    "ProviderQueryError",
    "ProviderUnavailableError",
    "Path",
]
