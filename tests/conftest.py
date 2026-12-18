from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.config import PROJECT_ROOT, Settings
from app.db import Database


def make_image_bytes(
    width: int = 744,
    height: int = 1039,
    color: tuple[int, int, int] = (200, 30, 40),
    fmt: str = "JPEG",
    label: str = "",
) -> bytes:
    """Create a real, decodable image for tests."""
    image = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, width - 1, height - 1], outline=(255, 255, 255), width=6)
    if label:
        draw.rectangle([20, 20, width - 20, 90], fill=(255, 255, 255))
        draw.text((32, 36), label, fill=(0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, fmt)
    return buffer.getvalue()


@pytest.fixture
def jpeg_bytes() -> bytes:
    return make_image_bytes()


@pytest.fixture
def tmp_settings(tmp_path: Path) -> Settings:
    settings = Settings(
        base_dir=tmp_path,
        data_dir=tmp_path / "data",
        output_dir=tmp_path / "output",
        enable_online=True,
        scrydex_min_interval=0.0,
        pokemontcg_min_interval=0.0,
        http_max_retries=0,
        http_timeout=2.0,
    )
    settings.ensure_dirs()
    return settings


@pytest.fixture
def app_settings(tmp_path: Path) -> Settings:
    """Settings for API tests: real static dir, temp data/output, no network."""
    settings = Settings(
        base_dir=PROJECT_ROOT,
        data_dir=tmp_path / "data",
        output_dir=tmp_path / "output",
        enable_online=False,
        scrydex_min_interval=0.0,
        pokemontcg_min_interval=0.0,
        http_max_retries=0,
        http_timeout=2.0,
    )
    settings.ensure_dirs()
    return settings


@pytest.fixture
def database(tmp_settings: Settings):
    db = Database(tmp_settings.db_url)
    db.init_db()
    yield db
    db.dispose()


@pytest.fixture
def pdf_env(tmp_path: Path):
    from types import SimpleNamespace

    data_dir = tmp_path / "data"
    (data_dir / "cards").mkdir(parents=True)
    (data_dir / "back").mkdir(parents=True)
    (data_dir / "uploads").mkdir(parents=True)
    return SimpleNamespace(data_dir=data_dir, tmp_path=tmp_path)
