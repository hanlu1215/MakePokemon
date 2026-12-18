"""SQLite persistence layer (SQLAlchemy 2.x)."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Card(Base):
    """A card record cached from an online provider or stored locally."""

    __tablename__ = "cards"
    __table_args__ = (UniqueConstraint("source", "card_id", name="uq_cards_source_card_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    card_id: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="local", nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    set_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    set_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    set_code: Mapped[str] = mapped_column(String(32), default="", nullable=False, index=True)
    card_number: Mapped[str] = mapped_column(String(32), default="", nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    language_code: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    image_small: Mapped[str] = mapped_column(Text, default="", nullable=False)
    image_large: Mapped[str] = mapped_column(Text, default="", nullable=False)
    image_local_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    supertype: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    @property
    def key(self) -> str:
        return f"{self.source}:{self.card_id}"


class Deck(Base):
    __tablename__ = "decks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="Untitled Deck", nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    settings_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    items: Mapped[list["DeckCard"]] = relationship(
        back_populates="deck",
        cascade="all, delete-orphan",
        order_by="DeckCard.position",
        lazy="selectin",
    )
    outputs: Mapped[list["PdfOutput"]] = relationship(
        back_populates="deck",
        cascade="all, delete-orphan",
        order_by="PdfOutput.id.desc()",
        lazy="selectin",
    )

    @property
    def settings(self) -> dict:
        try:
            data = json.loads(self.settings_json or "{}")
            return data if isinstance(data, dict) else {}
        except (ValueError, TypeError):
            return {}


class DeckCard(Base):
    __tablename__ = "deck_cards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deck_id: Mapped[int] = mapped_column(
        ForeignKey("decks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Parsed from the deck list
    line_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    print_quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    set_code: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    number: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(16), default="pokemon", nullable=False)
    raw_line: Mapped[str] = mapped_column(Text, default="", nullable=False)
    needs_confirmation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Matching state
    status: Mapped[str] = mapped_column(String(16), default="NOT_FOUND", nullable=False)
    match_strategy: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    match_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    candidates_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    matched_card_id: Mapped[int | None] = mapped_column(
        ForeignKey("cards.id", ondelete="SET NULL"), nullable=True
    )
    manual_image_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    deck: Mapped[Deck] = relationship(back_populates="items")
    matched_card: Mapped[Card | None] = relationship(lazy="joined")

    @property
    def candidate_keys(self) -> list[str]:
        try:
            data = json.loads(self.candidates_json or "[]")
            return [str(x) for x in data] if isinstance(data, list) else []
        except (ValueError, TypeError):
            return []


class PdfOutput(Base):
    __tablename__ = "pdf_outputs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deck_id: Mapped[int] = mapped_column(
        ForeignKey("decks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    path: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="both", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    front_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    back_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settings_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    summary_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    deck: Mapped[Deck] = relationship(back_populates="outputs")


class Database:
    """Small wrapper around the engine and session factory."""

    def __init__(self, db_url: str) -> None:
        connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
        self.engine = create_engine(db_url, connect_args=connect_args, future=True)
        if db_url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _pragmas(dbapi_conn, _record):  # pragma: no cover - driver callback
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                # Better behaviour when several LAN users hit the shared SQLite
                # file at once: WAL lets reads continue during a write, and the
                # busy timeout waits instead of failing immediately.
                try:
                    cursor.execute("PRAGMA journal_mode=WAL")
                except Exception:  # pragma: no cover - e.g. filesystems without WAL
                    pass
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()
        self.SessionLocal = sessionmaker(
            bind=self.engine, autoflush=False, expire_on_commit=False, class_=Session
        )

    def init_db(self) -> None:
        Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()
