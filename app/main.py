"""FastAPI application: local-only HTTP API + static frontend."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .config import Settings
from .db import Database, PdfOutput
from .deck_parser import CATEGORY_LABELS
from .deck_service import STATUS_LABELS, DeckService, DeckServiceError
from .image_utils import ImageValidationError, validate_upload_metadata
from .layout import (
    DEFAULT_CARD_HEIGHT_MM,
    DEFAULT_CARD_WIDTH_MM,
    DEFAULT_PRINT_SETTINGS,
    PAPER_SIZES_MM,
    aspect_mismatch,
    effective_dpi,
)
from .pdf_engine import PdfBlockedError, PdfLowResAckRequired
from .pdf_service import PDFService
from .providers.base import CardQuery, ImageDownloadError
from .providers.service import CardService, SearchResult, card_to_dict
from .zh_aliases import contains_cjk, english_aliases_for
from .schemas import (
    AddCardToListRequest,
    BulkItemsRequest,
    ConfirmItemRequest,
    CreateDeckRequest,
    CreatePrintListRequest,
    ExportRequest,
    MatchDeckRequest,
    ParseRequest,
    SearchItemRequest,
    UpdateDeckRequest,
    UpdateItemRequest,
)


def create_app(
    settings: Settings | None = None,
    *,
    card_service: CardService | None = None,
    db: Database | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.ensure_dirs()
    if db is None:
        db = card_service.db if card_service is not None else Database(settings.db_url)
    db.init_db()
    if card_service is None:
        card_service = CardService(settings, db)
    deck_service = DeckService(settings, db, card_service)
    pdf_service = PDFService(settings, db, deck_service)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            try:
                card_service.close()
            finally:
                db.dispose()

    app = FastAPI(
        title="Pokémon TCG Print Studio",
        version=__version__,
        description="Local-only trading card print workstation.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.card_service = card_service
    app.state.deck_service = deck_service
    app.state.pdf_service = pdf_service

    # Reject DNS-rebinding style requests with foreign Host headers.  Desktop
    # default only allows loopback; Docker/LAN deployments configure
    # POKEPRINT_ALLOWED_HOSTS (e.g. "*" or "192.168.1.50,nas.local").
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=list(settings.allowed_hosts) or ["127.0.0.1", "localhost", "testserver"],
    )

    # ------------------------------------------------------------------ errors
    @app.exception_handler(DeckServiceError)
    async def _deck_error(_request: Request, exc: DeckServiceError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail()})

    @app.exception_handler(ImageValidationError)
    async def _image_error(_request: Request, exc: ImageValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": {"message": str(exc)}})

    @app.exception_handler(PdfBlockedError)
    async def _pdf_blocked(_request: Request, exc: PdfBlockedError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "detail": {
                    "code": "pdf_blocked",
                    "message": "无法生成 PDF，请先处理以下问题。",
                    "errors": exc.errors,
                    "preflight": exc.preflight,
                }
            },
        )

    @app.exception_handler(PdfLowResAckRequired)
    async def _pdf_low_res(_request: Request, exc: PdfLowResAckRequired) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "detail": {
                    "code": "low_res_ack_required",
                    "message": "存在低于建议分辨率的图片，请确认后重新导出。",
                    "low_res": exc.preflight.get("low_res", []),
                    "preflight": exc.preflight,
                }
            },
        )

    # ------------------------------------------------------------------ static
    static_dir = settings.static_dir
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    for folder, directory in (
        ("cards", settings.cards_dir),
        ("uploads", settings.uploads_dir),
        ("back", settings.back_dir),
    ):
        app.mount(f"/media/{folder}", StaticFiles(directory=str(directory)), name=f"media-{folder}")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html", media_type="text/html; charset=utf-8")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)

    # ------------------------------------------------------------------ system
    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "app": "pokemon-tcg-print-studio", "version": __version__}

    @app.get("/api/config")
    def config() -> dict:
        return {
            "app": "pokemon-tcg-print-studio",
            "version": __version__,
            "providers": card_service.provider_status(),
            "papers": {
                name: {"width_mm": w, "height_mm": h} for name, (w, h) in PAPER_SIZES_MM.items()
            },
            "default_settings": DEFAULT_PRINT_SETTINGS,
            "limits": {
                "max_upload_bytes": settings.max_upload_bytes,
                "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
                "max_image_pixels": settings.max_image_pixels,
                "max_image_side": settings.max_image_side,
                "allowed_extensions": [".jpg", ".jpeg", ".png", ".webp"],
            },
            "status_labels": STATUS_LABELS,
            "category_labels": CATEGORY_LABELS,
        }

    @app.get("/api/example-deck")
    def example_deck(lang: str = Query(default="en", pattern="^(en|zh)$")) -> dict:
        filename = "deck_sample_zh.txt" if lang == "zh" else "deck_sample.txt"
        path = settings.base_dir / "examples" / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail={"message": "示例卡组文件不存在。"})
        return {"lang": lang, "text": path.read_text(encoding="utf-8")}

    # --------------------------------------------------- single-card search
    @app.get("/api/cards/search")
    def search_cards(
        name: str = Query(default="", max_length=120),
        set_code: str = Query(default="", max_length=24),
        number: str = Query(default="", max_length=24),
        refresh: int = Query(default=1, ge=0, le=1),
    ) -> dict:
        """Search the card database for a single card (manual add workflow).

        Online-first by default so name searches surface every candidate the
        provider knows (and fall back to the local cache when offline).  Pass
        ``refresh=0`` to allow the fast cache-first path.

        Simplified Chinese names: whether they match directly depends on the
        configured data source (Scrydex coverage is whatever the API returns;
        PokemonTCG is English-only).  If a Chinese-name search returns nothing,
        a small reference alias table maps common Simplified Chinese names to
        English card names (e.g. 友好宝芬 → Buddy-Buddy Poffin) and retries; the
        response then carries ``alias`` so the UI can explain the conversion.
        """
        clean_name = " ".join(name.split())
        clean_code = set_code.strip().upper()
        clean_number = number.strip()
        if not clean_name and not (clean_code and clean_number):
            raise HTTPException(
                status_code=422,
                detail={"message": "请输入卡牌名称，或同时填写系列代码与卡牌编号。"},
            )
        force = bool(refresh)
        query = CardQuery(
            name=clean_name, set_code=clean_code, number=clean_number, limit=40
        )
        result = card_service.search(query, force_refresh=force)
        alias_info = None
        alias_errors: list[str] = []

        if clean_name and contains_cjk(clean_name) and not result.cards:
            for alias in english_aliases_for(clean_name):
                attempts = [
                    CardQuery(name=alias, set_code=clean_code, number=clean_number, limit=40)
                ]
                if clean_code or clean_number:
                    # Chinese set codes often differ from English data sources; retry
                    # with the translated name only as a last resort.
                    attempts.append(CardQuery(name=alias, limit=40))
                for attempt in attempts:
                    alias_result = card_service.search(attempt, force_refresh=force)
                    if alias_result.cards:
                        result = alias_result
                        note = f"简中名称“{clean_name}”已按参考译名换算为英文名“{alias}”搜索"
                        if (clean_code or clean_number) and not (attempt.set_code or attempt.number):
                            note += "（未限定系列代码/编号，因为中文系列代码可能与英文数据源不一致）"
                        alias_info = {"original": clean_name, "alias": alias, "note": note}
                        break
                    alias_errors.extend(alias_result.errors)
                if alias_info is not None:
                    break
            if alias_info is None and alias_errors:
                merged = list(result.errors) + alias_errors
                result = SearchResult(
                    cards=result.cards,
                    source=result.source,
                    cached=result.cached,
                    errors=list(dict.fromkeys(merged)),
                )

        cards = list(result.cards)[:24]
        errors = list(result.errors)
        # Make sure the first results have thumbnails cached (the service only
        # downloads images for its own candidate limit).
        for card in cards[:12]:
            if card.image_local_path:
                continue
            try:
                card_service.ensure_image(card)
            except ImageDownloadError as exc:
                errors.append(f"图片下载失败（{card.name or card.card_id}）：{exc}")
        results = []
        for card in cards:
            payload = card_to_dict(card, settings)
            width, height = payload.get("image_width"), payload.get("image_height")
            if width and height:
                payload["dpi"] = round(
                    effective_dpi(width, height, DEFAULT_CARD_WIDTH_MM, DEFAULT_CARD_HEIGHT_MM), 1
                )
                payload["aspect_deviation"] = round(
                    aspect_mismatch(width, height, DEFAULT_CARD_WIDTH_MM, DEFAULT_CARD_HEIGHT_MM), 4
                )
            else:
                payload["dpi"] = None
                payload["aspect_deviation"] = None
            results.append(payload)
        return {
            "results": results,
            "count": len(results),
            "source": result.source,
            "cached": bool(result.cached),
            "errors": list(dict.fromkeys(errors)),
            "query": {"name": clean_name, "set_code": clean_code, "number": clean_number},
            "refresh": force,
            "alias": alias_info,
        }

    # --------------------------------------------------- manual print lists
    @app.post("/api/print-lists", status_code=201)
    def create_print_list(payload: CreatePrintListRequest | None = None) -> dict:
        return deck_service.create_blank_deck(payload.name if payload else "")

    @app.post("/api/print-lists/{list_id}/items/from-card")
    def add_card_to_print_list(list_id: int, payload: AddCardToListRequest) -> dict:
        return deck_service.add_card_to_list(list_id, payload.card_key, payload.quantity)

    @app.post("/api/print-lists/{list_id}/items/from-card-manual")
    async def add_card_to_print_list_with_manual_image(
        list_id: int,
        card_key: str = Form(...),
        quantity: int = Form(default=1),
        file: UploadFile = File(...),
    ) -> dict:
        raw = await _read_upload(file, settings)
        return deck_service.add_card_with_upload(list_id, card_key, quantity=quantity, raw_image=raw)

    @app.post("/api/print-lists/{list_id}/items/custom")
    async def add_custom_card_to_print_list(
        list_id: int,
        name: str = Form(...),
        set_code: str = Form(default=""),
        number: str = Form(default=""),
        quantity: int = Form(default=1),
        file: UploadFile = File(...),
    ) -> dict:
        raw = await _read_upload(file, settings)
        return deck_service.add_custom_card(
            list_id, name, set_code=set_code, number=number, quantity=quantity, raw_image=raw
        )

    @app.delete("/api/print-lists/{list_id}/items")
    def clear_print_list_items(list_id: int) -> dict:
        return deck_service.clear_items(list_id)

    @app.delete("/api/print-lists/{list_id}/items/{item_id}")
    def delete_print_list_item(list_id: int, item_id: int) -> dict:
        return deck_service.delete_item(list_id, item_id)

    # ------------------------------------------------------------------ parsing
    @app.post("/api/decks/parse")
    def parse_deck(payload: ParseRequest) -> dict:
        return deck_service.parse_preview(payload.text)

    # -------------------------------------------------------------------- decks
    @app.post("/api/decks", status_code=201)
    def create_deck(payload: CreateDeckRequest) -> dict:
        return deck_service.create_deck(payload.name, payload.text, match=payload.match)

    @app.get("/api/decks")
    def list_decks() -> dict:
        return {"decks": deck_service.list_decks()}

    @app.get("/api/decks/{deck_id}")
    def get_deck(deck_id: int) -> dict:
        return deck_service.get_deck(deck_id)

    @app.patch("/api/decks/{deck_id}")
    def update_deck(deck_id: int, payload: UpdateDeckRequest) -> dict:
        return deck_service.update_deck(deck_id, payload.name, payload.settings)

    @app.delete("/api/decks/{deck_id}")
    def delete_deck(deck_id: int) -> dict:
        deck_service.delete_deck(deck_id)
        return {"ok": True}

    @app.post("/api/decks/{deck_id}/save")
    def save_deck(deck_id: int) -> dict:
        return deck_service.save_snapshot(deck_id)

    # -------------------------------------------------------------------- items
    @app.patch("/api/decks/{deck_id}/items/{item_id}")
    def update_item(deck_id: int, item_id: int, payload: UpdateItemRequest) -> dict:
        return deck_service.update_item(
            deck_id, item_id, quantity=payload.quantity, print_quantity=payload.print_quantity
        )

    @app.post("/api/decks/{deck_id}/items/bulk")
    def bulk_items(deck_id: int, payload: BulkItemsRequest) -> dict:
        return deck_service.bulk_update_items(deck_id, payload.action, payload.items)

    @app.post("/api/decks/{deck_id}/match")
    def match_deck(deck_id: int, payload: MatchDeckRequest | None = None) -> dict:
        payload = payload or MatchDeckRequest()
        return deck_service.match_items(
            deck_id,
            force_refresh=payload.force_refresh,
            only_unresolved=payload.only_unresolved,
            item_ids=payload.item_ids,
        )

    @app.post("/api/decks/{deck_id}/items/{item_id}/confirm")
    def confirm_item(deck_id: int, item_id: int, payload: ConfirmItemRequest) -> dict:
        return deck_service.confirm_item(deck_id, item_id, payload.card_key)

    @app.post("/api/decks/{deck_id}/items/{item_id}/search")
    def search_item(deck_id: int, item_id: int, payload: SearchItemRequest | None = None) -> dict:
        force = payload.force_refresh if payload is not None else True
        return deck_service.re_search_item(deck_id, item_id, force_refresh=force)

    @app.post("/api/decks/{deck_id}/items/{item_id}/skip")
    def skip_item(deck_id: int, item_id: int) -> dict:
        return deck_service.skip_item(deck_id, item_id)

    @app.post("/api/decks/{deck_id}/items/{item_id}/manual-image")
    async def manual_image(deck_id: int, item_id: int, file: UploadFile = File(...)) -> dict:
        raw = await _read_upload(file, settings)
        return deck_service.manual_image(deck_id, item_id, raw)

    @app.post("/api/back-image")
    async def upload_back_image(file: UploadFile = File(...)) -> dict:
        raw = await _read_upload(file, settings)
        return card_service.save_back_image(raw)

    # ---------------------------------------------------------------------- PDF
    @app.post("/api/decks/{deck_id}/preflight")
    def preflight(deck_id: int, mode: str = Query(default="both", pattern="^(both|front|back)$")) -> dict:
        return pdf_service.preflight(deck_id, mode)

    @app.post("/api/decks/{deck_id}/export")
    def export_pdf(deck_id: int, payload: ExportRequest) -> dict:
        return pdf_service.export(deck_id, payload.mode, allow_low_res=payload.allow_low_res)

    @app.get("/api/decks/{deck_id}/outputs")
    def deck_outputs(deck_id: int) -> dict:
        deck = deck_service.get_deck(deck_id)
        return {"outputs": deck["outputs"]}

    @app.get("/api/decks/{deck_id}/calibration.pdf")
    def calibration_pdf(deck_id: int) -> FileResponse:
        path, filename = pdf_service.calibration(deck_id)
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=filename,
            content_disposition_type="inline",
        )

    @app.get("/api/outputs/{output_id}/file")
    def output_file(output_id: int, inline: int = 0) -> FileResponse:
        with db.session() as session:
            output = session.get(PdfOutput, output_id)
        if output is None:
            raise HTTPException(status_code=404, detail={"message": "PDF 输出记录不存在。"})
        try:
            path = Path(output.path).resolve()
            path.relative_to(settings.output_dir.resolve())
        except (ValueError, OSError):
            raise HTTPException(status_code=404, detail={"message": "PDF 文件路径无效。"})
        if not path.is_file():
            raise HTTPException(status_code=404, detail={"message": "PDF 文件已不存在，请重新生成。"})
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=output.filename,
            content_disposition_type="inline" if inline else "attachment",
        )

    return app


async def _read_upload(file: UploadFile, settings: Settings) -> bytes:
    validate_upload_metadata(file.filename or "", file.content_type)
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise ImageValidationError(
            f"图片文件过大，最大允许 {settings.max_upload_bytes // (1024 * 1024)} MB。"
        )
    if not data:
        raise ImageValidationError("上传的文件为空。")
    return data


def __getattr__(name: str):
    # Lazy ASGI app so importing ``create_app`` in tests has no side effects.
    if name == "app":
        global _app
        try:
            return _app
        except NameError:
            _app = create_app()
            return _app
    raise AttributeError(name)


__all__ = ["create_app"]
