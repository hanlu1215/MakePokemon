"""Pydantic request/response schemas."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .layout import DEFAULT_PRINT_SETTINGS


class PrintSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    paper: Literal["A4", "A5", "Letter"] = "A4"
    card_width_mm: float = Field(default=63.0, ge=20.0, le=250.0)
    card_height_mm: float = Field(default=88.0, ge=20.0, le=300.0)
    columns: int = Field(default=3, ge=1, le=12)
    gap_x_mm: float = Field(default=3.0, ge=0.0, le=50.0)
    gap_y_mm: float = Field(default=3.0, ge=0.0, le=50.0)
    margin_mm: float = Field(default=5.0, ge=0.0, le=60.0)
    cut_marks: bool = True
    card_border: bool = False
    back_enabled: bool = False
    duplex: bool = False
    flip: Literal["long", "short"] = "long"
    offset_x_mm: float = Field(default=0.0, ge=-50.0, le=50.0)
    offset_y_mm: float = Field(default=0.0, ge=-50.0, le=50.0)
    back_image: str | None = None
    warn_dpi: int = Field(default=300, ge=72, le=1200)

    @field_validator("back_image")
    @classmethod
    def _clean_back_image(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = str(value).strip().replace("\\", "/")
        return value or None

    def to_storage(self) -> dict[str, Any]:
        data = self.model_dump()
        return data


def merge_print_settings(
    existing: dict[str, Any] | None, updates: dict[str, Any] | None
) -> PrintSettings:
    merged: dict[str, Any] = dict(DEFAULT_PRINT_SETTINGS)
    if existing:
        merged.update(existing)
    if updates:
        merged.update(updates)
    return PrintSettings(**merged)


class ParseRequest(BaseModel):
    text: str = Field(default="", max_length=1_000_000)


class CreateDeckRequest(BaseModel):
    name: str = Field(default="", max_length=200)
    text: str = Field(min_length=1, max_length=1_000_000)
    match: bool = True


class UpdateDeckRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    settings: dict[str, Any] | None = None


class UpdateItemRequest(BaseModel):
    quantity: int | None = Field(default=None, ge=1, le=999)
    print_quantity: int | None = Field(default=None, ge=0, le=999)


class BulkItemsRequest(BaseModel):
    action: Literal["all", "none", "update"]
    items: list[dict[str, int]] = Field(default_factory=list)


class ConfirmItemRequest(BaseModel):
    card_key: str = Field(min_length=3, max_length=400)


class SearchItemRequest(BaseModel):
    force_refresh: bool = True


class MatchDeckRequest(BaseModel):
    force_refresh: bool = True
    only_unresolved: bool = False
    item_ids: list[int] | None = None


class ExportRequest(BaseModel):
    mode: Literal["both", "front", "back"] = "both"
    allow_low_res: bool = False


class PreflightRequest(BaseModel):
    mode: Literal["both", "front", "back"] = "both"


class CreatePrintListRequest(BaseModel):
    name: str = Field(default="", max_length=200)


class AddCardToListRequest(BaseModel):
    card_key: str = Field(min_length=3, max_length=400)
    quantity: int = Field(default=1, ge=1, le=99)
