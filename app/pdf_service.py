"""DB-aware PDF export service: preflight, generation, output records."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Settings
from .db import Database, Deck, PdfOutput, utcnow
from .deck_service import DeckService, DeckServiceError
from .pdf_engine import (
    PdfBlockedError,
    PdfLowResAckRequired,
    generate_calibration_pdf,
    generate_pdf,
    preflight as engine_preflight,
)

_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _filename_part(value: str, fallback: str = "deck") -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub("_", str(value or ""))
    cleaned = " ".join(cleaned.split()).strip(" ._")
    cleaned = cleaned[:40].strip(" ._")
    return cleaned or fallback


def output_to_dict(output: PdfOutput) -> dict[str, Any]:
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


class PDFService:
    def __init__(self, settings: Settings, db: Database, deck_service: DeckService) -> None:
        self.settings = settings
        self.db = db
        self.deck_service = deck_service

    def preflight(self, deck_id: int, mode: str = "both") -> dict[str, Any]:
        deck = self.deck_service.get_deck(deck_id)
        return engine_preflight(deck, mode, data_dir=self.settings.data_dir)

    def export(self, deck_id: int, mode: str = "both", allow_low_res: bool = False) -> dict[str, Any]:
        deck = self.deck_service.get_deck(deck_id)
        pre = engine_preflight(deck, mode, data_dir=self.settings.data_dir)
        if not pre["ok"]:
            raise PdfBlockedError(pre["errors"], pre)
        if pre["needs_low_res_ack"] and not allow_low_res:
            raise PdfLowResAckRequired(pre)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = f"{_filename_part(deck['name'])}_deck{deck_id}_{timestamp}_{mode}"
        self.settings.pdf_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{base}.pdf"
        counter = 1
        while (self.settings.pdf_dir / filename).exists():
            counter += 1
            filename = f"{base}_{counter}.pdf"
        path = self.settings.pdf_dir / filename

        try:
            result = generate_pdf(
                deck, mode, path, data_dir=self.settings.data_dir, allow_low_res=allow_low_res
            )
        except Exception:
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass
            raise

        summary = {
            "preflight": {
                k: pre[k]
                for k in (
                    "total_cards",
                    "print_entries",
                    "per_page",
                    "front_pages",
                    "back_pages",
                    "pages",
                    "mode",
                    "duplex_active",
                    "needs_low_res_ack",
                    "low_res",
                    "aspect_warnings",
                    "warnings",
                )
            },
            "result": result,
            "allow_low_res": bool(allow_low_res),
        }
        with self.db.session() as session:
            deck_row = session.get(Deck, deck_id)
            if deck_row is None:
                try:
                    path.unlink()
                except OSError:
                    pass
                raise DeckServiceError("卡组项目不存在或已被删除。", status_code=404)
            output = PdfOutput(
                deck_id=deck_id,
                filename=filename,
                path=str(path),
                mode=mode,
                size_bytes=int(result["size_bytes"]),
                pages=int(result["pages"]),
                front_pages=int(result["front_pages"]),
                back_pages=int(result["back_pages"]),
                settings_json=json.dumps(deck["settings"], ensure_ascii=False),
                summary_json=json.dumps(summary, ensure_ascii=False),
            )
            session.add(output)
            session.flush()
            deck_row.updated_at = utcnow()
            output_id = output.id
            output_dict = output_to_dict(output)

        return {
            "output": output_dict,
            "preflight": pre,
            "size_bytes": int(result["size_bytes"]),
            "pages": int(result["pages"]),
            "front_pages": int(result["front_pages"]),
            "back_pages": int(result["back_pages"]),
            "filename": filename,
            "low_res_acknowledged": bool(result["low_res_acknowledged"]),
            "warnings": pre["warnings"],
        }

    def calibration(self, deck_id: int) -> tuple[Path, str]:
        deck = self.deck_service.get_deck(deck_id)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"calibration_deck{deck_id}_{timestamp}.pdf"
        self.settings.pdf_dir.mkdir(parents=True, exist_ok=True)
        path = self.settings.pdf_dir / filename
        try:
            generate_calibration_pdf(deck["settings"], path, deck_data=deck)
        except PdfBlockedError:
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass
            raise
        return path, filename
