"""Application paths and runtime configuration.

All secrets are read from environment variables (or a local ``.env`` file) on
the backend only.  Nothing in this module is ever exposed to the browser.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_allowed_hosts() -> list[str]:
    """Comma-separated POKEPRINT_ALLOWED_HOSTS (``*`` allows any Host header)."""
    raw = os.getenv("POKEPRINT_ALLOWED_HOSTS")
    if raw is None or not raw.strip():
        return ["127.0.0.1", "localhost", "testserver"]
    hosts = [item.strip() for item in raw.split(",") if item.strip()]
    return hosts or ["127.0.0.1", "localhost", "testserver"]


@dataclass
class Settings:
    """Runtime settings.  Tests build their own instance pointing at tmp dirs."""

    base_dir: Path = PROJECT_ROOT
    data_dir: Path | None = None
    output_dir: Path | None = None
    db_url: str | None = None

    # Online providers (never sent to the frontend)
    enable_online: bool = True
    scrydex_api_key: str = ""
    scrydex_team_id: str = ""
    scrydex_language: str = ""
    scrydex_base_url: str = "https://api.scrydex.com"
    scrydex_min_interval: float = 0.25
    pokemontcg_api_key: str = ""
    pokemontcg_base_url: str = "https://api.pokemontcg.io/v2"
    pokemontcg_min_interval: float = 0.25

    # Simplified Chinese catalogue (CardCorpus) with best-effort HD images
    # from the public PokeInvest Chinese image mirror. No API key needed.
    cardcorpus_enabled: bool = True
    cardcorpus_base_url: str = "https://pokemon.cardcorpus.com/v1"
    cardcorpus_image_cdn: str = "https://img.cardcorpus.com/s1"
    cardcorpus_catalog: str = "zh-hans"
    cardcorpus_hd_images: bool = True
    cardcorpus_catalog_ttl: float = 7 * 24 * 3600
    cardcorpus_min_interval: float = 0.4
    pokeinvest_base_url: str = "https://www.pokeinvest.io"
    pokeinvest_image_base_url: str = (
        "https://pokeinvest-japanese-card-images.nyc3.cdn.digitaloceanspaces.com/mirror/p"
    )
    http_timeout: float = 15.0
    http_max_retries: int = 2
    max_candidate_images: int = 8

    # Upload / decoding limits
    max_upload_bytes: int = 15 * 1024 * 1024
    max_image_pixels: int = 30_000_000
    max_image_side: int = 10_000
    max_deck_text_bytes: int = 512 * 1024

    # Server binding.  The desktop launcher (app.launch) always binds 127.0.0.1;
    # the Docker image sets POKEPRINT_HOST=0.0.0.0 so LAN clients can connect.
    host: str = "127.0.0.1"
    port: int = 8000
    # Host header allow-list enforced by TrustedHostMiddleware.  Desktop default
    # only accepts loopback; the Docker image sets POKEPRINT_ALLOWED_HOSTS=* (or
    # the NAS IP / hostname) so LAN browsers work.
    allowed_hosts: list[str] = field(
        default_factory=lambda: ["127.0.0.1", "localhost", "testserver"]
    )

    # Extra provider instances for tests; when None the real providers are built.
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.allowed_hosts:
            self.allowed_hosts = ["127.0.0.1", "localhost", "testserver"]
        self.allowed_hosts = [str(h).strip() for h in self.allowed_hosts if str(h).strip()] or [
            "127.0.0.1", "localhost", "testserver"
        ]
        self.base_dir = Path(self.base_dir).resolve()
        if self.data_dir is None:
            self.data_dir = self.base_dir / "data"
        if self.output_dir is None:
            self.output_dir = self.base_dir / "output"
        self.data_dir = Path(self.data_dir).resolve()
        self.output_dir = Path(self.output_dir).resolve()
        if self.db_url is None:
            db_path = (self.data_dir / "pokeprint.db").as_posix()
            self.db_url = f"sqlite:///{db_path}"

    # --- derived directories -------------------------------------------------
    @property
    def cards_dir(self) -> Path:
        return self.data_dir / "cards"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def decks_dir(self) -> Path:
        return self.data_dir / "decks"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def back_dir(self) -> Path:
        return self.data_dir / "back"

    @property
    def pdf_dir(self) -> Path:
        return self.output_dir / "pdf"

    @property
    def static_dir(self) -> Path:
        return self.base_dir / "app" / "static"

    def ensure_dirs(self) -> None:
        for directory in (
            self.data_dir,
            self.cards_dir,
            self.cache_dir,
            self.decks_dir,
            self.uploads_dir,
            self.back_dir,
            self.output_dir,
            self.pdf_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def rel_path(self, path: Path | str) -> str:
        """Return a POSIX-style path relative to the project root when possible."""
        p = Path(path).resolve()
        try:
            return p.relative_to(self.base_dir).as_posix()
        except ValueError:
            return p.as_posix()

    def abs_path(self, rel: str | Path) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else (self.base_dir / p).resolve()

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        return cls(
            base_dir=PROJECT_ROOT,
            enable_online=_env_bool("ENABLE_ONLINE_PROVIDERS", True),
            scrydex_api_key=os.getenv("SCRYDEX_API_KEY", "").strip(),
            scrydex_team_id=os.getenv("SCRYDEX_TEAM_ID", "").strip(),
            scrydex_language=os.getenv("SCRYDEX_LANGUAGE", "").strip().lower(),
            scrydex_base_url=os.getenv("SCRYDEX_BASE_URL", "https://api.scrydex.com").rstrip("/"),
            scrydex_min_interval=_env_float("SCRYDEX_MIN_INTERVAL", 0.25),
            pokemontcg_api_key=os.getenv("POKEMONTCG_API_KEY", "").strip(),
            pokemontcg_base_url=os.getenv(
                "POKEMONTCG_BASE_URL", "https://api.pokemontcg.io/v2"
            ).rstrip("/"),
            pokemontcg_min_interval=_env_float("POKEMONTCG_MIN_INTERVAL", 0.25),
            cardcorpus_enabled=_env_bool("CARDCORPUS_ENABLED", True),
            cardcorpus_base_url=os.getenv(
                "CARDCORPUS_BASE_URL", "https://pokemon.cardcorpus.com/v1"
            ).rstrip("/"),
            cardcorpus_image_cdn=os.getenv(
                "CARDCORPUS_IMAGE_CDN", "https://img.cardcorpus.com/s1"
            ).rstrip("/"),
            cardcorpus_catalog=os.getenv("CARDCORPUS_CATALOG", "zh-hans").strip() or "zh-hans",
            cardcorpus_hd_images=_env_bool("CARDCORPUS_HD_IMAGES", True),
            cardcorpus_catalog_ttl=_env_float(
                "CARDCORPUS_CATALOG_TTL", 7 * 24 * 3600
            ),
            cardcorpus_min_interval=_env_float("CARDCORPUS_MIN_INTERVAL", 0.4),
            pokeinvest_base_url=os.getenv(
                "POKEINVEST_BASE_URL", "https://www.pokeinvest.io"
            ).rstrip("/"),
            pokeinvest_image_base_url=os.getenv(
                "POKEINVEST_IMAGE_BASE_URL",
                "https://pokeinvest-japanese-card-images.nyc3.cdn.digitaloceanspaces.com/mirror/p",
            ).rstrip("/"),
            http_timeout=_env_float("HTTP_TIMEOUT", 15.0),
            http_max_retries=int(_env_float("HTTP_MAX_RETRIES", 2)),
            host=os.getenv("POKEPRINT_HOST", "127.0.0.1").strip() or "127.0.0.1",
            port=int(_env_float("POKEPRINT_PORT", 8000)),
            allowed_hosts=_env_allowed_hosts(),
        )
