"""LocalProvider: search cards already cached in the local SQLite database."""
from __future__ import annotations

from sqlalchemy import select

from ..db import Card, Database
from ..matching_utils import (
    FUZZY_MIN_SIMILARITY,
    codes_match,
    name_similarity,
    normalize_name,
    normalize_number,
    numbers_match,
)
from .base import CardDataProvider, CardQuery


class LocalProvider(CardDataProvider):
    name = "local"
    label = "本地缓存"
    online = False

    def __init__(self, db: Database) -> None:
        self.db = db

    def is_configured(self) -> bool:
        return True

    def search(self, query: CardQuery) -> list[Card]:
        with self.db.session() as session:
            cards = list(session.scalars(select(Card).order_by(Card.id.desc())).all())

        code = (query.set_code or "").strip()
        number = (query.number or "").strip()
        name = (query.name or "").strip()
        set_name = (query.set_name or "").strip()

        filtered: list[Card] = []
        for card in cards:
            if code and not codes_match(card.set_code, code):
                continue
            if number and not numbers_match(card.card_number, number):
                continue
            if set_name and not _set_name_matches(card.set_name, set_name):
                continue
            filtered.append(card)

        if name:
            scored = [(name_similarity(card.name, name), card) for card in filtered]
            if code or number:
                good = [pair for pair in scored if pair[0] >= 0.6]
                pool = good if good else scored
            else:
                pool = [pair for pair in scored if pair[0] >= FUZZY_MIN_SIMILARITY]
            pool.sort(
                key=lambda pair: (
                    -pair[0],
                    0 if pair[1].image_local_path else 1,
                    pair[1].id,
                )
            )
            result = [card for _, card in pool]
        else:
            filtered.sort(
                key=lambda card: (0 if card.image_local_path else 1, card.id)
            )
            result = filtered

        limit = max(1, int(query.limit or 30))
        return result[:limit]


def _set_name_matches(candidate: str, wanted: str) -> bool:
    a, b = normalize_name(candidate), normalize_name(wanted)
    if not a or not b:
        return False
    return a == b or a in b or b in a


__all__ = ["LocalProvider", "normalize_number"]
