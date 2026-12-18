"""Deck / project management: parsing, matching persistence, item edits."""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError as PydanticValidationError
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from .card_matcher import (
    STATUS_AMBIGUOUS,
    STATUS_MANUAL,
    STATUS_MATCHED,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED,
    CardMatcher,
    MatchOutcome,
)
from .config import Settings
from .db import Card, Database, Deck, DeckCard, PdfOutput, utcnow
from .deck_parser import CATEGORY_LABELS, DeckParser, guess_category
from .image_utils import ImageValidationError, media_url
from .layout import (
    ASPECT_WARN_TOLERANCE,
    DEFAULT_PRINT_SETTINGS,
    DPI_TOLERANCE,
    aspect_mismatch,
    compute_layout,
    effective_dpi,
)
from .matching_utils import (
    normalize_code,
    normalize_name,
    normalize_number,
    normalize_supertype,
)
from .providers.base import ImageDownloadError
from .providers.service import CardService, card_to_dict
from .schemas import PrintSettings, merge_print_settings

STATUS_LABELS = {
    STATUS_MATCHED: "已确认",
    STATUS_AMBIGUOUS: "多候选待确认",
    STATUS_NOT_FOUND: "未找到",
    STATUS_MANUAL: "手动图片",
    STATUS_SKIPPED: "已跳过",
}
PRINTABLE_STATUSES = {STATUS_MATCHED, STATUS_MANUAL}


class DeckServiceError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        errors: list[dict[str, Any]] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.errors = errors or []
        self.extra = extra or {}

    def detail(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"message": self.message}
        if self.errors:
            payload["errors"] = self.errors
        payload.update(self.extra)
        return payload


def _safe_deck_name(name: str | None) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(name or ""))
    cleaned = " ".join(cleaned.split())[:120]
    return cleaned or "未命名卡组"


class DeckService:
    def __init__(self, settings: Settings, db: Database, card_service: CardService) -> None:
        self.settings = settings
        self.db = db
        self.card_service = card_service
        self.parser = DeckParser()
        self.matcher = CardMatcher(card_service.search)

    # ------------------------------------------------------------------ parsing
    def parse_preview(self, text: str) -> dict[str, Any]:
        if len((text or "").encode("utf-8")) > self.settings.max_deck_text_bytes:
            raise DeckServiceError(
                f"卡组文本过长（最大 {self.settings.max_deck_text_bytes // 1024} KB）。",
                status_code=422,
            )
        return self.parser.parse(text or "").to_dict()

    def create_deck(self, name: str, text: str, match: bool = True) -> dict[str, Any]:
        text = text or ""
        if len(text.encode("utf-8")) > self.settings.max_deck_text_bytes:
            raise DeckServiceError(
                f"卡组文本过长（最大 {self.settings.max_deck_text_bytes // 1024} KB）。",
                status_code=422,
            )
        parsed = self.parser.parse(text)
        if parsed.errors or not parsed.cards:
            raise DeckServiceError(
                "卡组文本存在无法解析的行，请修正后再导入。",
                status_code=422,
                errors=[e.to_dict() for e in parsed.errors],
                extra={"warnings": parsed.warnings},
            )
        with self.db.session() as session:
            deck = Deck(
                name=_safe_deck_name(name),
                raw_text=text,
                settings_json=json.dumps(DEFAULT_PRINT_SETTINGS, ensure_ascii=False),
            )
            session.add(deck)
            session.flush()
            deck_id = deck.id
            for position, parsed_card in enumerate(parsed.cards):
                session.add(
                    DeckCard(
                        deck_id=deck_id,
                        position=position,
                        line_number=parsed_card.line_number,
                        quantity=parsed_card.quantity,
                        print_quantity=parsed_card.quantity,
                        name=parsed_card.name,
                        set_code=parsed_card.set_code,
                        number=parsed_card.number,
                        category=parsed_card.category,
                        raw_line=parsed_card.raw_line,
                        needs_confirmation=parsed_card.needs_confirmation,
                        status=STATUS_NOT_FOUND,
                        match_strategy="none",
                        match_note="等待搜索",
                        candidates_json="[]",
                    )
                )
        if match:
            self.match_items(deck_id, force_refresh=False)
        return self.get_deck(deck_id)

    # ------------------------------------------------------------------- reads
    def list_decks(self) -> list[dict[str, Any]]:
        with self.db.session() as session:
            decks = list(
                session.scalars(
                    select(Deck).order_by(Deck.updated_at.desc(), Deck.id.desc())
                ).all()
            )
            return [self._summary(deck) for deck in decks]

    def get_deck(self, deck_id: int) -> dict[str, Any]:
        with self.db.session() as session:
            deck = session.get(Deck, deck_id)
            if deck is None:
                raise DeckServiceError("卡组项目不存在或已被删除。", status_code=404)
            return self._serialize_deck(session, deck)

    def _summary(self, deck: Deck) -> dict[str, Any]:
        counts = {STATUS_MATCHED: 0, STATUS_AMBIGUOUS: 0, STATUS_NOT_FOUND: 0, STATUS_MANUAL: 0, STATUS_SKIPPED: 0}
        for item in deck.items:
            counts[item.status] = counts.get(item.status, 0) + 1
        total_cards = sum(item.quantity for item in deck.items)
        print_total = sum(
            item.print_quantity for item in deck.items if item.status != STATUS_SKIPPED
        )
        return {
            "id": deck.id,
            "name": deck.name,
            "created_at": deck.created_at.isoformat() if deck.created_at else None,
            "updated_at": deck.updated_at.isoformat() if deck.updated_at else None,
            "entry_count": len(deck.items),
            "total_cards": total_cards,
            "print_total": print_total,
            "status_counts": counts,
            "output_count": len(deck.outputs),
            "needs_attention": counts[STATUS_AMBIGUOUS] + counts[STATUS_NOT_FOUND],
        }

    # --------------------------------------------------------------- serializing
    def _serialize_deck(self, session: Session, deck: Deck) -> dict[str, Any]:
        try:
            settings_model = merge_print_settings(deck.settings, None)
        except PydanticValidationError:
            settings_model = PrintSettings(**DEFAULT_PRINT_SETTINGS)
        settings = settings_model.to_storage()
        layout = compute_layout(settings)

        all_keys: list[str] = []
        for item in deck.items:
            all_keys.extend(item.candidate_keys)
        card_map = self._load_cards_by_keys(session, all_keys)
        matched_ids = [item.matched_card_id for item in deck.items if item.matched_card_id is not None]
        matched_cards: dict[int, Card] = {}
        if matched_ids:
            for row in session.scalars(select(Card).where(Card.id.in_(matched_ids))).all():
                matched_cards[row.id] = row

        items_out: list[dict[str, Any]] = []
        counts = {c: 0 for c in CATEGORY_LABELS}
        low_res_count = 0
        aspect_count = 0
        missing_image_count = 0
        unresolved_entries = 0
        unresolved_cards = 0
        print_total = 0
        print_entries = 0

        for item in deck.items:
            effective_pq = 0 if item.status == STATUS_SKIPPED else max(0, int(item.print_quantity or 0))
            if effective_pq > 0:
                print_total += effective_pq
                print_entries += 1

            candidates = []
            candidate_keys = item.candidate_keys
            for key in candidate_keys:
                card = card_map.get(key)
                if card is not None:
                    candidates.append(card_to_dict(card, self.settings))

            selected_card = (
                matched_cards.get(item.matched_card_id) if item.matched_card_id is not None else None
            )

            image_rel: str | None = None
            image_source: str | None = None
            if item.status == STATUS_MANUAL:
                rel = self._local_image_rel(item.manual_image_path)
                if rel:
                    image_rel, image_source = rel, "manual"
            elif item.status == STATUS_MATCHED and selected_card is not None:
                rel = self._local_image_rel(selected_card.image_local_path)
                if rel:
                    image_rel, image_source = rel, "card"

            image_url = media_url(image_rel) if image_rel else None
            width = height = None
            dpi = None
            warnings: list[str] = []
            image_mismatch = None
            if image_rel:
                dims = self._image_dims(self.settings.data_dir / image_rel)
                if dims is None:
                    image_url = None
                    image_rel = None
                    image_source = None
                else:
                    width, height = dims
                    dpi = round(effective_dpi(width, height, layout.card_w_mm, layout.card_h_mm), 1)
                    image_mismatch = aspect_mismatch(width, height, layout.card_w_mm, layout.card_h_mm)
                    if dpi < settings_model.warn_dpi - DPI_TOLERANCE:
                        low_res_count += 1
                        warnings.append(
                            f"图片分辨率偏低：{width}×{height} px，按当前卡牌尺寸打印约为 {dpi:.0f} DPI（建议 ≥ {settings_model.warn_dpi} DPI）。"
                        )
                    if image_mismatch > ASPECT_WARN_TOLERANCE:
                        aspect_count += 1
                        warnings.append(
                            f"图片比例与卡牌尺寸不一致（偏差 {image_mismatch:.0%}），将保持比例留白显示，不会被拉伸。"
                        )

            image_missing = item.status in PRINTABLE_STATUSES and not image_url
            if image_missing:
                missing_image_count += 1
                if item.status == STATUS_MANUAL:
                    warnings.append("手动上传的图片文件丢失，请重新上传。")
                elif selected_card is not None and not (selected_card.image_large or selected_card.image_small):
                    warnings.append("该卡牌的在线数据没有图片地址，请上传图片替换。")
                else:
                    warnings.append("卡牌图片尚未缓存，请重新搜索或手动上传图片。")

            if item.status in (STATUS_AMBIGUOUS, STATUS_NOT_FOUND) and effective_pq > 0:
                unresolved_entries += 1
                unresolved_cards += effective_pq

            counts[item.category] = counts.get(item.category, 0) + int(item.quantity or 0)

            items_out.append(
                {
                    "id": item.id,
                    "position": item.position,
                    "line_number": item.line_number,
                    "raw_line": item.raw_line,
                    "quantity": item.quantity,
                    "print_quantity": item.print_quantity,
                    "effective_print_quantity": effective_pq,
                    "selected": effective_pq > 0,
                    "name": item.name,
                    "set_code": item.set_code,
                    "number": item.number,
                    "needs_confirmation": bool(item.needs_confirmation),
                    "category": item.category,
                    "category_label": CATEGORY_LABELS.get(item.category, item.category),
                    "status": item.status,
                    "status_label": STATUS_LABELS.get(item.status, item.status),
                    "match_strategy": item.match_strategy,
                    "match_note": item.match_note,
                    "candidates": candidates,
                    "candidate_count": len(candidates),
                    "selected_card": card_to_dict(selected_card, self.settings) if (item.status == STATUS_MATCHED and selected_card is not None) else None,
                    "linked_card_key": selected_card.key if selected_card is not None else None,
                    "image_url": image_url,
                    "image_source": image_source,
                    "image_width": width,
                    "image_height": height,
                    "effective_dpi": dpi,
                    "aspect_mismatch": round(image_mismatch, 4) if image_mismatch is not None else None,
                    "image_missing": image_missing,
                    "warnings": warnings,
                }
            )

        total_cards = sum(item.quantity for item in deck.items)
        # Projects built by manually searching / adding single cards are print
        # lists, not 60-card decks, so the 60-card deck-size warning is skipped.
        manual_list = all(int(item.line_number or 0) == 0 for item in deck.items)
        deck_warnings: list[str] = []
        if deck.items and total_cards != 60 and not manual_list:
            deck_warnings.append(
                f"卡组总数为 {total_cards} 张，不是标准的 60 张（仍可继续打印）。"
            )
        if unresolved_entries:
            deck_warnings.append(
                f"还有 {unresolved_entries} 项卡牌未完成匹配（待打印 {unresolved_cards} 张），需要人工确认、上传图片或跳过。"
            )
        if missing_image_count:
            deck_warnings.append(f"有 {missing_image_count} 项已匹配卡牌缺少本地图片。")
        if low_res_count:
            deck_warnings.append(f"有 {low_res_count} 张图片低于建议的 {settings_model.warn_dpi} DPI。")
        if aspect_count:
            deck_warnings.append(f"有 {aspect_count} 张图片比例与卡牌尺寸不一致，将按比例留白。")

        skipped = sum(1 for item in deck.items if item.status == STATUS_SKIPPED)
        stats = {
            "total_cards": total_cards,
            "entry_count": len(deck.items),
            "counts": {c: counts.get(c, 0) for c in CATEGORY_LABELS},
            "print_total": print_total,
            "print_entries": print_entries,
            "skipped_entries": skipped,
            "manual_list": manual_list,
            "deck_size_ok": total_cards == 60,
            "unresolved_entries": unresolved_entries,
            "missing_image_count": missing_image_count,
            "low_res_count": low_res_count,
            "aspect_warning_count": aspect_count,
            "warnings": deck_warnings,
            "deck_size_warning": next(
                (w for w in deck_warnings if "不是标准的 60 张" in w), None
            ),
        }

        return {
            "id": deck.id,
            "name": deck.name,
            "raw_text": deck.raw_text,
            "created_at": deck.created_at.isoformat() if deck.created_at else None,
            "updated_at": deck.updated_at.isoformat() if deck.updated_at else None,
            "settings": settings,
            "layout": layout.to_dict(),
            "stats": stats,
            "items": items_out,
            "outputs": [self._output_dict(o) for o in deck.outputs],
        }

    def _local_image_rel(self, rel_path: str | None) -> str | None:
        if not rel_path:
            return None
        norm = str(rel_path).replace("\\", "/").lstrip("/")
        if ".." in norm.split("/"):
            return None
        data_root = self.settings.data_dir.resolve()
        try:
            full = (data_root / norm).resolve()
            full.relative_to(data_root)
        except (ValueError, OSError):
            return None
        return norm if full.is_file() else None

    @staticmethod
    def _image_dims(path) -> tuple[int, int] | None:
        try:
            with Image.open(path) as image:
                return int(image.size[0]), int(image.size[1])
        except Exception:
            return None

    @staticmethod
    def _load_cards_by_keys(session: Session, keys: list[str]) -> dict[str, Card]:
        pairs: set[tuple[str, str]] = set()
        sources: set[str] = set()
        ids: set[str] = set()
        for key in keys:
            if not key or ":" not in key:
                continue
            source, card_id = key.split(":", 1)
            if not source or not card_id:
                continue
            pairs.add((source, card_id))
            sources.add(source)
            ids.add(card_id)
        if not pairs:
            return {}
        rows = session.scalars(
            select(Card).where(Card.source.in_(sources), Card.card_id.in_(ids))
        ).all()
        return {row.key: row for row in rows if (row.source, row.card_id) in pairs}

    @staticmethod
    def _output_dict(output: PdfOutput) -> dict[str, Any]:
        return {
            "id": output.id,
            "filename": output.filename,
            "url": f"/api/outputs/{output.id}/file",
            "download_url": f"/api/outputs/{output.id}/file?inline=0",
            "inline_url": f"/api/outputs/{output.id}/file?inline=1",
            "mode": output.mode,
            "size_bytes": output.size_bytes,
            "pages": output.pages,
            "front_pages": output.front_pages,
            "back_pages": output.back_pages,
            "created_at": output.created_at.isoformat() if output.created_at else None,
        }

    # ------------------------------------------------------------- deck editing
    def update_deck(self, deck_id: int, name: str | None, settings_updates: dict[str, Any] | None) -> dict[str, Any]:
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            if name is not None:
                deck.name = _safe_deck_name(name)
            if settings_updates is not None:
                try:
                    merged = merge_print_settings(deck.settings, settings_updates)
                except PydanticValidationError as exc:
                    raise DeckServiceError(
                        "打印设置无效：" + "；".join(
                            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
                        ),
                        status_code=422,
                    ) from exc
                data = merged.to_storage()
                back = data.get("back_image")
                existing_back = deck.settings.get("back_image")
                if back is not None and back != existing_back:
                    # Only validate when the back image is being changed, so an
                    # unrelated setting edit is not blocked by a missing back file.
                    rel = self._local_image_rel(back)
                    if not rel or not rel.startswith("back/"):
                        raise DeckServiceError("卡背图片不存在或路径无效，请重新上传。", status_code=422)
                    data["back_image"] = rel
                deck.settings_json = json.dumps(data, ensure_ascii=False)
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def delete_deck(self, deck_id: int) -> None:
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            pdf_paths = [output.path for output in deck.outputs if output.path]
            session.delete(deck)
            session.flush()
        # Only generated PDFs owned by this project are removed.  Cached card
        # images in data/cards/ and manual uploads are never deleted here.
        for path in pdf_paths:
            try:
                resolved = self.settings.abs_path(path)
                resolved.relative_to(self.settings.output_dir.resolve())
                if resolved.is_file():
                    resolved.unlink()
            except (ValueError, OSError):
                pass

    def _deck_or_raise(self, session: Session, deck_id: int) -> Deck:
        deck = session.get(Deck, deck_id)
        if deck is None:
            raise DeckServiceError("卡组项目不存在或已被删除。", status_code=404)
        return deck

    def _item_or_raise(self, session: Session, deck_id: int, item_id: int) -> tuple[Deck, DeckCard]:
        deck = self._deck_or_raise(session, deck_id)
        item = session.get(DeckCard, item_id)
        if item is None or item.deck_id != deck_id:
            raise DeckServiceError("卡牌条目不存在。", status_code=404)
        return deck, item

    # ------------------------------------------------------- manual print lists
    def create_blank_deck(self, name: str = "") -> dict[str, Any]:
        """Create an empty print list (project) for manual single-card adding."""
        from datetime import datetime

        clean = " ".join(str(name or "").split())[:120]
        if not clean:
            clean = f"打印清单 {datetime.now().strftime('%m-%d %H:%M')}"
        with self.db.session() as session:
            deck = Deck(
                name=_safe_deck_name(clean),
                raw_text="",
                settings_json=json.dumps(DEFAULT_PRINT_SETTINGS, ensure_ascii=False),
            )
            session.add(deck)
            session.flush()
            deck_id = deck.id
        return self.get_deck(deck_id)

    def _card_source_note(self, row: Card) -> str:
        note = f"通过手动搜索添加：{row.name}"
        if row.set_code or row.card_number:
            note += f" [{row.set_code} {row.card_number}]"
        if row.language_code or row.language:
            lang = " ".join(x for x in (row.language_code, row.language) if x)
            note += f"（{lang}）"
        if not self._local_image_rel(row.image_local_path):
            note += "；图片尚未缓存，请重新搜索或手动上传图片。"
        return note

    def add_card_to_list(self, deck_id: int, card_key: str, quantity: int = 1) -> dict[str, Any]:
        """Add one specific card from search results to a print list.

        Adding the same card again increments its quantity instead of creating
        a duplicate row.  The file is downloaded/validated before the row is
        committed; if the image cannot be fetched the row is still created with
        an explicit warning so the user can upload an image in the print list.
        """
        quantity = max(1, min(99, int(quantity or 1)))
        card = self.card_service.find_card(card_key)
        if card is None:
            raise DeckServiceError("所选卡牌不存在，请重新搜索。", status_code=404)
        if not self.card_service._has_local_image(card):
            try:
                self.card_service.ensure_image(card)
            except ImageDownloadError:
                pass  # surfaced in match_note / image_missing on the serialized item
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            row = session.scalar(
                select(Card).where(Card.source == card.source, Card.card_id == card.card_id)
            )
            if row is None:
                raise DeckServiceError("所选卡牌不存在，请重新搜索。", status_code=404)
            category = normalize_supertype(row.supertype) or guess_category(row.name)
            existing = next(
                (
                    it
                    for it in deck.items
                    if it.status in (STATUS_MATCHED, STATUS_MANUAL)
                    and it.matched_card_id == row.id
                ),
                None,
            )
            note = self._card_source_note(row)
            if existing is not None:
                existing.quantity = min(999, int(existing.quantity or 0) + quantity)
                existing.print_quantity = min(
                    existing.quantity, int(existing.print_quantity or 0) + quantity
                )
                if existing.status == STATUS_MATCHED:
                    # Keep an explicit manual upload in place when the same card is
                    # added again from search results.
                    if category:
                        existing.category = category
                    existing.match_note = note
                    keys = existing.candidate_keys
                    if card_key not in keys:
                        keys = [card_key] + keys
                    existing.candidates_json = json.dumps(keys[:12], ensure_ascii=False)
            else:
                position = max((int(it.position or 0) for it in deck.items), default=-1) + 1
                raw_line = " ".join(
                    part for part in (str(quantity), row.name, row.set_code, row.card_number) if part
                )
                session.add(
                    DeckCard(
                        deck_id=deck.id,
                        position=position,
                        line_number=0,
                        quantity=quantity,
                        print_quantity=quantity,
                        name=row.name,
                        set_code=row.set_code,
                        number=row.card_number,
                        category=category,
                        raw_line=raw_line,
                        needs_confirmation=False,
                        status=STATUS_MATCHED,
                        match_strategy="manual_search",
                        match_note=note,
                        candidates_json=json.dumps([card_key], ensure_ascii=False),
                        matched_card_id=row.id,
                    )
                )
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def add_card_with_upload(
        self, deck_id: int, card_key: str, quantity: int = 1, raw_image: bytes | None = None
    ) -> dict[str, Any]:
        """Manually upload an image (e.g. HD scan) for a card found via search.

        * Card not in the list yet → creates a MANUAL row with the uploaded image.
        * Card already in the list   → replaces its image with the upload (keeps
          the existing quantity / print quantity and the link to the card).
        The online card metadata is kept as the identity (``matched_card_id``),
        so adding the same card from search again merges into this row.
        """
        if raw_image is None:
            raise DeckServiceError("请上传卡牌图片（JPG / PNG / WEBP）。", status_code=422)
        card = self.card_service.find_card(card_key)
        if card is None:
            raise DeckServiceError("所选卡牌不存在，请重新搜索。", status_code=404)
        try:
            info = self.card_service.save_manual_image(raw_image)
        except ImageValidationError as exc:
            raise DeckServiceError(str(exc), status_code=422) from exc
        quantity = max(1, min(99, int(quantity or 1)))
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            row = session.scalar(
                select(Card).where(Card.source == card.source, Card.card_id == card.card_id)
            )
            if row is None:
                raise DeckServiceError("所选卡牌不存在，请重新搜索。", status_code=404)
            category = normalize_supertype(row.supertype) or guess_category(row.name)
            label = row.name
            if row.set_code or row.card_number:
                label += f" [{row.set_code} {row.card_number}]"
            note = (
                f"使用手动上传的高清图片（{info['width']}×{info['height']} px）"
                f"作为“{label}”的卡图。"
            )
            existing = next(
                (
                    it
                    for it in deck.items
                    if it.status in (STATUS_MATCHED, STATUS_MANUAL)
                    and it.matched_card_id == row.id
                ),
                None,
            )
            if existing is not None:
                existing.manual_image_path = info["path"]
                existing.status = STATUS_MANUAL
                existing.match_note = note
                existing.matched_card_id = row.id
                if category:
                    existing.category = category
            else:
                position = max((int(it.position or 0) for it in deck.items), default=-1) + 1
                raw_line = " ".join(
                    part for part in (str(quantity), row.name, row.set_code, row.card_number) if part
                )
                session.add(
                    DeckCard(
                        deck_id=deck.id,
                        position=position,
                        line_number=0,
                        quantity=quantity,
                        print_quantity=quantity,
                        name=row.name,
                        set_code=row.set_code,
                        number=row.card_number,
                        category=category,
                        raw_line=raw_line,
                        needs_confirmation=False,
                        status=STATUS_MANUAL,
                        match_strategy="manual_upload",
                        match_note=note,
                        candidates_json="[]",
                        matched_card_id=row.id,
                        manual_image_path=info["path"],
                    )
                )
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def add_custom_card(
        self,
        deck_id: int,
        name: str,
        set_code: str = "",
        number: str = "",
        quantity: int = 1,
        raw_image: bytes | None = None,
    ) -> dict[str, Any]:
        """Manually add a card that is not in any online / local database."""
        clean_name = " ".join(str(name or "").split())[:120]
        if not clean_name:
            raise DeckServiceError("请输入卡牌名称。", status_code=422)
        if raw_image is None:
            raise DeckServiceError("请上传卡牌图片（JPG / PNG / WEBP）。", status_code=422)
        quantity = max(1, min(99, int(quantity or 1)))
        clean_code = str(set_code or "").strip().upper()[:20]
        clean_number = str(number or "").strip()[:20]
        with self.db.session() as session:
            self._deck_or_raise(session, deck_id)
        try:
            info = self.card_service.save_manual_image(raw_image)
        except ImageValidationError as exc:
            raise DeckServiceError(str(exc), status_code=422) from exc
        note = f"手动添加的自定义卡牌，使用上传图片（{info['width']}×{info['height']} px）。"
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            existing = next(
                (
                    it
                    for it in deck.items
                    if it.status == STATUS_MANUAL
                    and it.name == clean_name
                    and it.set_code == clean_code
                    and it.number == clean_number
                ),
                None,
            )
            if existing is not None:
                existing.quantity = min(999, int(existing.quantity or 0) + quantity)
                existing.print_quantity = min(
                    existing.quantity, int(existing.print_quantity or 0) + quantity
                )
                existing.manual_image_path = info["path"]
                existing.match_note = note
            else:
                position = max((int(it.position or 0) for it in deck.items), default=-1) + 1
                raw_line = " ".join(
                    part for part in (str(quantity), clean_name, clean_code, clean_number) if part
                )
                session.add(
                    DeckCard(
                        deck_id=deck.id,
                        position=position,
                        line_number=0,
                        quantity=quantity,
                        print_quantity=quantity,
                        name=clean_name,
                        set_code=clean_code,
                        number=clean_number,
                        category=guess_category(clean_name),
                        raw_line=raw_line,
                        needs_confirmation=False,
                        status=STATUS_MANUAL,
                        match_strategy="custom_manual",
                        match_note=note,
                        candidates_json="[]",
                        matched_card_id=None,
                        manual_image_path=info["path"],
                    )
                )
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def clear_items(self, deck_id: int) -> dict[str, Any]:
        """Remove every entry from a print list (cached images/files are kept)."""
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            for item in list(deck.items):
                session.delete(item)
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def delete_item(self, deck_id: int, item_id: int) -> dict[str, Any]:
        """Remove one entry from the print list (cached images are never deleted)."""
        with self.db.session() as session:
            deck, item = self._item_or_raise(session, deck_id, item_id)
            session.delete(item)
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def save_snapshot(self, deck_id: int) -> dict[str, Any]:
        """Persist an explicit JSON snapshot of the project under data/decks/."""
        deck = self.get_deck(deck_id)
        from datetime import datetime, timezone

        saved_at = datetime.now(timezone.utc).isoformat()
        self.settings.decks_dir.mkdir(parents=True, exist_ok=True)
        path = self.settings.decks_dir / f"deck_{deck_id}.json"
        snapshot = {"saved_at": saved_at, "app": "pokemon-tcg-print-studio", "deck": deck}
        tmp = path.with_suffix(".json.part")
        try:
            tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        with self.db.session() as session:
            row = session.get(Deck, deck_id)
            if row is not None:
                row.updated_at = utcnow()
        refreshed = self.get_deck(deck_id)
        return {
            "ok": True,
            "saved_at": saved_at,
            "snapshot": f"data/decks/deck_{deck_id}.json",
            "deck": refreshed,
        }

    # -------------------------------------------------------------- item edits
    def update_item(
        self,
        deck_id: int,
        item_id: int,
        *,
        quantity: int | None = None,
        print_quantity: int | None = None,
    ) -> dict[str, Any]:
        with self.db.session() as session:
            deck, item = self._item_or_raise(session, deck_id, item_id)
            self._apply_item_numbers(item, quantity, print_quantity)
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    @staticmethod
    def _apply_item_numbers(
        item: DeckCard, quantity: int | None, print_quantity: int | None
    ) -> None:
        if quantity is not None:
            new_quantity = max(1, min(999, int(quantity)))
            old_quantity = int(item.quantity or 1)
            if int(item.print_quantity or 0) == old_quantity:
                item.print_quantity = new_quantity
            else:
                item.print_quantity = min(int(item.print_quantity or 0), new_quantity)
            item.quantity = new_quantity
        if print_quantity is not None:
            item.print_quantity = max(0, min(int(print_quantity), int(item.quantity or 1)))

    def bulk_update_items(self, deck_id: int, action: str, items: list[dict[str, int]]) -> dict[str, Any]:
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            if action == "all":
                for item in deck.items:
                    item.print_quantity = item.quantity
            elif action == "none":
                for item in deck.items:
                    item.print_quantity = 0
            elif action == "update":
                by_id = {item.id: item for item in deck.items}
                for entry in items or []:
                    try:
                        item_id = int(entry.get("item_id"))
                    except (TypeError, ValueError):
                        continue
                    item = by_id.get(item_id)
                    if item is None:
                        continue
                    qty = entry.get("quantity")
                    pqty = entry.get("print_quantity")
                    self._apply_item_numbers(
                        item,
                        int(qty) if qty is not None else None,
                        int(pqty) if pqty is not None else None,
                    )
            else:
                raise DeckServiceError("不支持的批量操作。", status_code=422)
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    # ----------------------------------------------------------------- matching
    def match_items(
        self,
        deck_id: int,
        *,
        force_refresh: bool = True,
        only_unresolved: bool = False,
        item_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            all_items = list(deck.items)
            if item_ids is not None:
                wanted = set(int(i) for i in item_ids)
                targets = [item for item in all_items if item.id in wanted]
            elif only_unresolved:
                targets = [
                    item for item in all_items if item.status in (STATUS_AMBIGUOUS, STATUS_NOT_FOUND)
                ]
            else:
                targets = [
                    item for item in all_items if item.status not in (STATUS_SKIPPED, STATUS_MANUAL)
                ]
            queries = [
                {
                    "id": item.id,
                    "name": item.name,
                    "set_code": item.set_code,
                    "number": item.number,
                    "needs_confirmation": bool(item.needs_confirmation),
                }
                for item in targets
            ]

        outcomes: dict[int, MatchOutcome] = {}
        memo: dict[tuple, MatchOutcome] = {}
        for query in queries:
            memo_key = (
                normalize_name(query["name"]),
                normalize_code(query["set_code"]),
                normalize_number(query["number"]),
                query["needs_confirmation"],
            )
            outcome = memo.get(memo_key)
            if outcome is None:
                outcome = self.matcher.match(
                    name=query["name"],
                    set_code=query["set_code"],
                    number=query["number"],
                    needs_confirmation=query["needs_confirmation"],
                    force_refresh=force_refresh,
                )
                memo[memo_key] = outcome
            outcomes[query["id"]] = outcome

        with self.db.session() as session:
            deck = self._deck_or_raise(session, deck_id)
            by_id = {item.id: item for item in deck.items}
            for item_id, outcome in outcomes.items():
                item = by_id.get(item_id)
                if item is None:
                    continue
                self._apply_outcome(session, item, outcome)
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def re_search_item(self, deck_id: int, item_id: int, force_refresh: bool = True) -> dict[str, Any]:
        return self.match_items(deck_id, force_refresh=force_refresh, item_ids=[item_id])

    def _apply_outcome(self, session: Session, item: DeckCard, outcome: MatchOutcome) -> None:
        keys: list[str] = []
        for card in outcome.candidates:
            key = getattr(card, "key", None) or f"{card.source}:{card.card_id}"
            if key not in keys:
                keys.append(key)
        keys = keys[:12]
        card_map = self._load_cards_by_keys(session, keys)

        item.candidates_json = json.dumps(keys, ensure_ascii=False)
        item.match_strategy = outcome.strategy
        item.manual_image_path = None

        if outcome.status == STATUS_MATCHED and keys:
            selected = card_map.get(keys[0])
            if selected is not None:
                item.status = STATUS_MATCHED
                item.matched_card_id = selected.id
                note = outcome.note
                if not self._local_image_rel(selected.image_local_path):
                    note = (note + "；" if note else "") + "图片尚未缓存，请重新搜索或手动上传图片。"
                item.match_note = note
                category = normalize_supertype(selected.supertype)
                if category:
                    item.category = category
                return

        item.status = STATUS_AMBIGUOUS if outcome.status == STATUS_MATCHED else outcome.status
        item.matched_card_id = None
        item.match_note = outcome.note

    def confirm_item(self, deck_id: int, item_id: int, card_key: str) -> dict[str, Any]:
        card = self.card_service.find_card(card_key)
        if card is None:
            raise DeckServiceError("所选卡牌不存在于本地数据库，请重新搜索后再试。", status_code=404)
        image_error: str | None = None
        if not self.card_service._has_local_image(card):
            try:
                self.card_service.ensure_image(card)
            except ImageDownloadError as exc:
                image_error = str(exc)

        with self.db.session() as session:
            deck, item = self._item_or_raise(session, deck_id, item_id)
            row = session.scalar(
                select(Card).where(Card.source == card.source, Card.card_id == card.card_id)
            )
            if row is None:
                raise DeckServiceError("所选卡牌不存在于本地数据库。", status_code=404)
            item.matched_card_id = row.id
            item.status = STATUS_MATCHED
            item.manual_image_path = None
            if not item.match_strategy or item.match_strategy == "none":
                item.match_strategy = "manual_confirm"
            note = f"已人工确认：{row.name} [{row.set_code} {row.card_number}]"
            if row.language:
                note += f"（{row.language}）"
            if image_error:
                note += f"；图片下载失败：{image_error}，可手动上传图片。"
            item.match_note = note
            keys = item.candidate_keys
            if card_key not in keys:
                keys = [card_key] + keys
            item.candidates_json = json.dumps(keys[:12], ensure_ascii=False)
            category = normalize_supertype(row.supertype)
            if category:
                item.category = category
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def manual_image(self, deck_id: int, item_id: int, raw: bytes) -> dict[str, Any]:
        with self.db.session() as session:
            self._item_or_raise(session, deck_id, item_id)
        try:
            info = self.card_service.save_manual_image(raw)
        except ImageValidationError as exc:
            raise DeckServiceError(str(exc), status_code=422) from exc
        with self.db.session() as session:
            deck, item = self._item_or_raise(session, deck_id, item_id)
            item.manual_image_path = info["path"]
            item.status = STATUS_MANUAL
            item.match_note = f"已手动上传图片（{info['width']}×{info['height']} px）。"
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)

    def skip_item(self, deck_id: int, item_id: int) -> dict[str, Any]:
        with self.db.session() as session:
            deck, item = self._item_or_raise(session, deck_id, item_id)
            item.status = STATUS_SKIPPED
            item.matched_card_id = None
            item.match_note = "已跳过，不参与打印。"
            deck.updated_at = utcnow()
        return self.get_deck(deck_id)


__all__ = [
    "DeckService",
    "DeckServiceError",
    "STATUS_LABELS",
    "PRINTABLE_STATUSES",
    "normalize_number",
]
