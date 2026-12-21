"""Provider interface, shared HTTP plumbing and error types."""
from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx


# --------------------------------------------------------------------------- errors
class ProviderError(Exception):
    """Base class for all provider failures."""


class ProviderUnavailableError(ProviderError):
    """Network failure, timeout or 5xx response."""


class ProviderAuthError(ProviderError):
    """Missing / rejected credentials."""


class ProviderRateLimitError(ProviderError):
    """HTTP 429 after exhausting retries."""


class ProviderQueryError(ProviderError):
    """The provider rejected the query (HTTP 400/422 etc.)."""


class ImageDownloadError(Exception):
    """Image download or validation failed."""


# --------------------------------------------------------------------------- data
@dataclass
class CardQuery:
    name: str = ""
    set_code: str = ""
    number: str = ""
    set_name: str = ""
    limit: int = 30


@dataclass
class CardData:
    card_id: str
    name: str
    set_id: str = ""
    set_name: str = ""
    set_code: str = ""
    card_number: str = ""
    language: str = ""
    language_code: str = ""
    image_small: str = ""
    image_large: str = ""
    supertype: str = ""
    source: str = ""
    raw: dict[str, Any] = field(default_factory=dict)
    # Extra image URLs (tried in order if the primary image fails to download).
    image_fallbacks: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.card_id}"

    @property
    def best_image(self) -> str:
        return self.image_large or self.image_small


class CardDataProvider(ABC):
    """Unified interface implemented by every card data source."""

    name: str = "base"
    label: str = "Provider"
    online: bool = True

    @abstractmethod
    def is_configured(self) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    @abstractmethod
    def search(self, query: CardQuery) -> list[CardData]:  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - optional
        return None


# --------------------------------------------------------------------------- HTTP
class HttpProvider(CardDataProvider):
    """Common JSON GET logic: throttling, timeouts, retries and error mapping."""

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        timeout: float = 15.0,
        max_retries: int = 2,
        min_interval: float = 0.25,
        backoff_base: float = 0.5,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._owns_client = client is None
        self.client = client or httpx.Client(
            timeout=timeout, follow_redirects=True, headers={"User-Agent": "PokePrintStudio/1.0"}
        )
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.min_interval = max(0.0, float(min_interval))
        self.backoff_base = backoff_base
        self._sleep = sleep_fn
        self._rate_lock = threading.Lock()
        self._last_request = 0.0

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def _throttle(self) -> None:
        if self.min_interval <= 0:
            return
        with self._rate_lock:
            now = time.monotonic()
            wait = self.min_interval - (now - self._last_request)
            if wait > 0:
                self._sleep(wait)
            self._last_request = time.monotonic()

    def _retry_wait(self, attempt: int, retry_after: str | None = None) -> float:
        wait = self.backoff_base * (2 ** attempt)
        if retry_after:
            try:
                wait = max(wait, min(float(retry_after), 10.0))
            except ValueError:
                pass
        return min(wait, 10.0)

    def _request(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response | None:
        """GET a URL with retries. Returns the 200 response, or None for HTTP 404."""
        last_error: ProviderError | None = None
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                response = self.client.get(
                    url, params=params, headers=headers, timeout=timeout or self.timeout
                )
            except httpx.TimeoutException as exc:
                last_error = ProviderUnavailableError(f"请求超时：{exc}")
                if attempt < self.max_retries:
                    self._sleep(self._retry_wait(attempt))
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = ProviderUnavailableError(f"网络请求失败：{exc}")
                if attempt < self.max_retries:
                    self._sleep(self._retry_wait(attempt))
                    continue
                raise last_error from exc

            status = response.status_code
            if status == 200:
                return response
            if status in (401, 403):
                raise ProviderAuthError(
                    f"数据源拒绝认证（HTTP {status}），请检查 API Key / Team ID 或订阅状态。"
                )
            if status == 404:
                return None
            if status == 429:
                last_error = ProviderRateLimitError("数据源请求过于频繁（HTTP 429）。")
                if attempt < self.max_retries:
                    self._sleep(self._retry_wait(attempt, response.headers.get("Retry-After")))
                    continue
                raise last_error
            if 500 <= status < 600:
                last_error = ProviderUnavailableError(f"数据源暂时不可用（HTTP {status}）。")
                if attempt < self.max_retries:
                    self._sleep(self._retry_wait(attempt, response.headers.get("Retry-After")))
                    continue
                raise last_error
            # 400 / 422 / other 4xx: the query itself was rejected.
            body_hint = ""
            try:
                body_hint = response.text[:200].replace("\n", " ")
            except Exception:  # pragma: no cover - defensive
                pass
            raise ProviderQueryError(
                f"查询被数据源拒绝（HTTP {status}）{('：' + body_hint) if body_hint else ''}"
            )
        raise last_error or ProviderUnavailableError("数据源请求失败。")

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any | None:
        """GET a JSON document with retries.  Returns None for HTTP 404."""
        response = self._request(url, params=params, headers=headers, timeout=timeout)
        if response is None:
            return None
        try:
            return response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise ProviderUnavailableError("数据源返回了无法解析的响应。") from exc

    def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> str | None:
        """GET a text/HTML document with retries.  Returns None for HTTP 404."""
        response = self._request(url, params=params, headers=headers, timeout=timeout)
        return None if response is None else response.text
