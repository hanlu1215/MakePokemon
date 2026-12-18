"""Image validation, sanitising and upload helpers.

User uploads are never served as-is: they are size-limited, decoded with
Pillow, checked against pixel limits and re-encoded as plain JPEG files.
Downloaded card images are validated (format, dimensions, decode) before
being written to the cache.
"""
from __future__ import annotations

import io
import os
import uuid
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageFile, UnidentifiedImageError

ImageFile.LOAD_TRUNCATED_IMAGES = False

ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/pjpeg",
    "image/png",
    "image/webp",
}
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
DOWNLOAD_FORMATS = {"JPEG", "PNG"}


class ImageValidationError(ValueError):
    """Uploaded / downloaded data is not an acceptable image."""


@dataclass
class ImageInfo:
    format: str
    width: int
    height: int


@dataclass
class UploadedImage:
    filename: str
    width: int
    height: int
    size_bytes: int
    format: str = "JPEG"


def validate_upload_metadata(filename: str, content_type: str | None) -> None:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ImageValidationError(
            "仅支持 JPG、PNG、WEBP 图片（扩展名必须为 .jpg / .jpeg / .png / .webp）。"
        )
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype and ctype not in ALLOWED_CONTENT_TYPES:
        raise ImageValidationError("仅支持 JPG、PNG、WEBP 图片（Content-Type 不受支持）。")


def read_upload_limited(stream: BinaryIO, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ImageValidationError(
                f"图片文件过大，最大允许 {max_bytes // (1024 * 1024)} MB。"
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise ImageValidationError("上传的文件为空。")
    return data


def inspect_image_bytes(
    data: bytes, *, max_pixels: int = 30_000_000, max_side: int = 10_000
) -> ImageInfo:
    """Validate raw bytes as a decodable image within pixel/side limits."""
    if not data:
        raise ImageValidationError("图片内容为空。")
    if len(data) > 40 * 1024 * 1024:
        raise ImageValidationError("图片文件过大。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                fmt = (image.format or "").upper()
                width, height = image.size
                if width <= 0 or height <= 0:
                    raise ImageValidationError("图片尺寸无效。")
                if width > max_side or height > max_side:
                    raise ImageValidationError(
                        f"图片尺寸过大（最大允许 {max_side} × {max_side} 像素）。"
                    )
                if width * height > max_pixels:
                    raise ImageValidationError(
                        f"图片像素总量过大（最大允许 {max_pixels // 1_000_000} 百万像素）。"
                    )
                image.load()
                return ImageInfo(format=fmt, width=width, height=height)
    except ImageValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageValidationError("图片像素总量过大，已拒绝解码。") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise ImageValidationError("文件不是有效的图片，或图片已损坏。") from exc


def _to_rgb(image: Image.Image) -> Image.Image:
    has_alpha = image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    )
    if has_alpha:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    return image.convert("RGB")


def save_sanitized_upload(
    data: bytes,
    dest_dir: Path,
    *,
    max_pixels: int = 30_000_000,
    max_side: int = 10_000,
    prefix: str = "",
    format_hint: str = "",
) -> UploadedImage:
    """Decode, flatten and re-encode an uploaded image as JPEG atomically."""
    fmt = ""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                fmt = (image.format or "").upper()
                if fmt not in ("JPEG", "PNG", "WEBP"):
                    raise ImageValidationError("仅支持 JPG、PNG、WEBP 图片。")
                width, height = image.size
                if width < 16 or height < 16:
                    raise ImageValidationError("图片尺寸过小（至少 16 × 16 像素）。")
                _check_limits(width, height, max_pixels, max_side)
                image.load()
                rgb = _to_rgb(image)
                dest_dir.mkdir(parents=True, exist_ok=True)
                filename = f"{prefix}{uuid.uuid4().hex}.jpg"
                target = dest_dir / filename
                tmp = dest_dir / f".{filename}.part"
                try:
                    rgb.save(tmp, "JPEG", quality=95, optimize=True)
                    os.replace(tmp, target)
                finally:
                    if tmp.exists():
                        try:
                            tmp.unlink()
                        except OSError:
                            pass
    except ImageValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageValidationError("图片像素总量过大，已拒绝解码。") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise ImageValidationError("文件不是有效的图片，或图片已损坏。") from exc

    return UploadedImage(
        filename=filename,
        width=width,
        height=height,
        size_bytes=target.stat().st_size,
        format=format_hint or fmt,
    )


def _check_limits(width: int, height: int, max_pixels: int, max_side: int) -> None:
    if width > max_side or height > max_side:
        raise ImageValidationError(
            f"图片尺寸过大（最大允许 {max_side} × {max_side} 像素）。"
        )
    if width * height > max_pixels:
        raise ImageValidationError(
            f"图片像素总量过大（最大允许 {max_pixels // 1_000_000} 百万像素）。"
        )


def image_dimensions(path: Path) -> tuple[int, int]:
    """Return (width, height) for a cached image; safe for untrusted content."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path) as image:
            return int(image.size[0]), int(image.size[1])


def media_url(rel_path: str | None) -> str | None:
    """Map a data-dir relative image path to its /media URL."""
    if not rel_path:
        return None
    rel = str(rel_path).replace("\\", "/").lstrip("/")
    parts = rel.split("/", 1)
    if len(parts) != 2:
        return None
    folder, name = parts
    if folder not in ("cards", "uploads", "back") or "/" in name or ".." in name:
        return None
    return f"/media/{folder}/{name}"
